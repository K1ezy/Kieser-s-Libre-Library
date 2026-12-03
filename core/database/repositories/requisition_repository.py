import io
import csv
import re
import time
import uuid
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any

from core.database.repositories.base_repository import BaseRepository
from core.utils.security_utils import sanitize_csv_cell

logger = logging.getLogger("REQUISITION_REPOSITORY")


class RequisitionRepository(BaseRepository):
    """
    Unified repository for Student Book Requests & Faculty Curriculum Requisitions (FM-LIBS-002).
    Supports online/physical format preference, community upvoting, duplicate detection,
    student pending quotas, self-cancellation, staff notes, and catalog fulfillment linking.
    """

    VALID_STATUSES = [
        "Pending Review",
        "Approved",
        "In Procurement",
        "Available in Library",
        "Declined",
    ]
    VALID_FORMATS = [
        "Online / Digital",
        "Physical Copy",
        "Either",
    ]
    STUDENT_PENDING_LIMIT = 5

    async def count_user_pending(self, user_id: str) -> int:
        if self.db is None or not user_id:
            return 0
        try:
            return int(await self.db['faculty_requisitions'].count_documents({
                "faculty_id": str(user_id),
                "status": "Pending Review",
            }))
        except Exception as e:
            logger.error("Count pending requisitions error: %s", e)
            return 0

    async def create_requisition(
        self,
        faculty_id: str,
        faculty_name: str,
        email: str,
        department: str,
        book_title: str,
        author: str,
        course_code: str = "",
        course_title: str = "",
        edition_year: str = "",
        isbn: str = "",
        urgency: str = "Normal",
        justification: str = "",
        publisher: str = "",
        copyright_date: str = "",
        price: float = 0.0,
        copies: int = 1,
        college: str = "",
        requester_role: str = "faculty",
        requested_format: str = "Either",
    ) -> Dict[str, Any]:
        """Submits a new student book request or faculty book requisition (FM-LIBS-002)."""
        if self.db is None:
            return {"success": False, "error": "Database unavailable."}

        norm_role = (requester_role or "faculty").strip().lower()
        if norm_role == "student":
            pending_cnt = await self.count_user_pending(str(faculty_id))
            if pending_cnt >= self.STUDENT_PENDING_LIMIT:
                return {
                    "success": False,
                    "error": (
                        f"You already have {self.STUDENT_PENDING_LIMIT} pending requests. "
                        "Withdraw a pending request or wait for review before submitting another."
                    ),
                }

        norm_format = requested_format if requested_format in self.VALID_FORMATS else "Either"
        req_id = str(uuid.uuid4())
        now = time.time()
        uid = str(faculty_id)

        doc = {
            "id": req_id,
            "faculty_id": uid,
            "faculty_name": faculty_name.strip(),
            "requester_role": norm_role,
            "requested_format": norm_format,
            "email": email.strip().lower(),
            "department": department.strip().upper() or "GENERAL",
            "college": college.strip() or "College of Information Technology Education (CITE)",
            "book_title": book_title.strip(),
            "author": author.strip(),
            "publisher": publisher.strip(),
            "edition_year": edition_year.strip(),
            "copyright_date": copyright_date.strip(),
            "price": float(price or 0.0),
            "copies": int(copies or 1),
            "isbn": isbn.strip(),
            "course_code": course_code.strip().upper(),
            "course_title": course_title.strip(),
            "urgency": urgency.strip() or "Normal",
            "justification": justification.strip(),
            "status": "Pending Review",
            "upvoter_ids": [uid],
            "upvote_count": 1,
            "dean_approved": False,
            "reader_services_received": False,
            "college_librarian_noted": False,
            "admin_notes": "",
            "catalog_book_id": None,
            "created_at": now,
            "updated_at": now,
        }

        try:
            await self.db['faculty_requisitions'].insert_one(doc)
            return {"success": True, "requisition": self.clean_doc(doc)}
        except Exception as e:
            logger.error("Create Requisition Error: %s", e)
            return {"success": False, "error": str(e)}

    async def toggle_upvote(self, req_id: str, user_id: str) -> Dict[str, Any]:
        """Toggles a user's +1 demand vote on an existing book request."""
        if self.db is None or not req_id or not user_id:
            return {"success": False, "error": "Invalid request."}
        try:
            doc = await self.db['faculty_requisitions'].find_one({"id": req_id})
            if not doc:
                return {"success": False, "error": "Request not found."}
            uid = str(user_id)
            voters = [str(v) for v in (doc.get("upvoter_ids") or [])]
            if not voters and doc.get("faculty_id"):
                voters = [str(doc["faculty_id"])]

            if uid in voters:
                voters = [v for v in voters if v != uid]
                upvoted = False
            else:
                voters.append(uid)
                upvoted = True

            new_count = max(1, len(voters)) if voters else 0
            await self.db['faculty_requisitions'].update_one(
                {"id": req_id},
                {"$set": {"upvoter_ids": voters, "upvote_count": new_count, "updated_at": time.time()}},
            )
            return {"success": True, "upvoted": upvoted, "upvote_count": new_count}
        except Exception as e:
            logger.error("Toggle Upvote Error: %s", e)
            return {"success": False, "error": str(e)}

    async def cancel_requisition(self, req_id: str, user_id: str) -> Dict[str, Any]:
        """Allows a requester to withdraw their own Pending Review request."""
        if self.db is None or not req_id or not user_id:
            return {"success": False, "error": "Invalid request."}
        try:
            result = await self.db['faculty_requisitions'].delete_one({
                "id": req_id,
                "faculty_id": str(user_id),
                "status": "Pending Review",
            })
            if result.deleted_count > 0:
                return {"success": True}
            return {"success": False, "error": "Only your own Pending Review requests can be withdrawn."}
        except Exception as e:
            logger.error("Cancel Requisition Error: %s", e)
            return {"success": False, "error": str(e)}

    async def find_duplicate_matches(self, title: str, limit: int = 3) -> Dict[str, List[Dict[str, Any]]]:
        """Checks for closely matching titles already in the catalog or open request queue."""
        empty: Dict[str, List[Dict[str, Any]]] = {"catalog_matches": [], "request_matches": []}
        cleaned = (title or "").strip()
        if self.db is None or len(cleaned) < 3:
            return empty
        try:
            pattern = re.escape(cleaned[:60])
            cat_cursor = self.db['books'].find(
                {"title": {"$regex": pattern, "$options": "i"}},
                {"_id": 0, "id": 1, "title": 1, "display_author": 1, "file_type": 1},
            ).limit(limit)
            catalog_matches = await cat_cursor.to_list(length=limit)

            req_cursor = self.db['faculty_requisitions'].find(
                {
                    "book_title": {"$regex": pattern, "$options": "i"},
                    "status": {"$ne": "Declined"},
                },
            ).sort("upvote_count", -1).limit(limit)
            request_matches = self.clean_docs(await req_cursor.to_list(length=limit))
            return {"catalog_matches": catalog_matches, "request_matches": request_matches}
        except Exception as e:
            logger.error("Find Duplicate Matches Error: %s", e)
            return empty

    def generate_fmlibs002_csv(self, requisitions: List[Dict[str, Any]]) -> str:
        """Generates institutional FM-LIBS-002 Book Request Form compliant export."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Republic of the Philippines"])
        writer.writerow(["NORTH EASTERN MINDANAO STATE UNIVERSITY (NEMSU) - TANDAG CAMPUS"])
        writer.writerow(["BOOK REQUEST FORM (FM-LIBS-002)"])
        writer.writerow([f"Generated: {datetime.now().strftime('%Y-%m-%d %I:%M %p')}"])
        writer.writerow([])
        writer.writerow([
            "REQ ID", "TITLE", "AUTHOR", "EDITION", "PUBLISHER", "COPYRIGHT DATE",
            "EST. PRICE (PHP)", "COPIES", "REQUESTED BY", "REQUESTER ROLE", "FORMAT",
            "UPVOTES", "COLLEGE / DEPT", "COURSE CODE", "COURSE TITLE", "STATUS", "JUSTIFICATION",
        ])
        for r in requisitions:
            role_label = (r.get("requester_role") or "faculty").upper()
            fmt_label = r.get("requested_format") or "Physical Copy"
            upvotes = int(r.get("upvote_count", 1) or 1)
            writer.writerow([
                sanitize_csv_cell(r.get("id", "")),
                sanitize_csv_cell(r.get("book_title", "")),
                sanitize_csv_cell(r.get("author", "")),
                sanitize_csv_cell(r.get("edition_year", "-")),
                sanitize_csv_cell(r.get("publisher", "-")),
                sanitize_csv_cell(r.get("copyright_date", "-")),
                r.get("price", 0.0),
                r.get("copies", 1),
                sanitize_csv_cell(r.get("faculty_name", "")),
                sanitize_csv_cell(role_label),
                sanitize_csv_cell(fmt_label),
                upvotes,
                sanitize_csv_cell(r.get("department", "")),
                sanitize_csv_cell(r.get("course_code", "")),
                sanitize_csv_cell(r.get("course_title", "")),
                sanitize_csv_cell(r.get("status", "Pending Review")),
                sanitize_csv_cell(r.get("justification", "")),
            ])
        return output.getvalue()

    async def get_requisitions(
        self,
        faculty_id: Optional[str] = None,
        status: Optional[str] = None,
        requester_role: Optional[str] = None,
        requested_format: Optional[str] = None,
        sort_by: str = "newest",
        limit: int = 150,
    ) -> List[Dict[str, Any]]:
        """Queries requisitions with optional owner, status, role, format, and sort filters."""
        if self.db is None:
            return []
        try:
            query: Dict[str, Any] = {}
            if faculty_id and faculty_id.strip():
                query["faculty_id"] = str(faculty_id).strip()
            if status and status.strip() and status.strip() != "All":
                query["status"] = status.strip()
            if requester_role and requester_role.strip() and requester_role.strip() != "All":
                role_val = requester_role.strip().lower()
                if role_val == "faculty":
                    query["$or"] = [{"requester_role": "faculty"}, {"requester_role": {"$exists": False}}]
                else:
                    query["requester_role"] = role_val
            if requested_format and requested_format.strip() and requested_format.strip() != "All":
                query["requested_format"] = requested_format.strip()

            sort_spec = [("upvote_count", -1), ("created_at", -1)] if sort_by == "upvotes" else [("created_at", -1)]
            cursor = self.db['faculty_requisitions'].find(query).sort(sort_spec).limit(limit)
            docs = await cursor.to_list(length=limit)
            cleaned = self.clean_docs(docs)
            for d in cleaned:
                d.setdefault("requester_role", "faculty")
                d.setdefault("requested_format", "Physical Copy")
                d.setdefault("upvoter_ids", [d.get("faculty_id")] if d.get("faculty_id") else [])
                d.setdefault("upvote_count", max(1, len(d["upvoter_ids"])))
            return cleaned
        except Exception as e:
            logger.error("Get Requisitions Error: %s", e)
            return []

    async def update_status(
        self,
        req_id: str,
        new_status: str,
        admin_notes: str = "",
        catalog_book_id: Optional[str] = None,
    ) -> bool:
        """Updates procurement status (validated against VALID_STATUSES), staff notes, and catalog link."""
        if self.db is None or not req_id or new_status not in self.VALID_STATUSES:
            return False
        try:
            updates: Dict[str, Any] = {
                "status": new_status,
                "updated_at": time.time(),
            }
            if admin_notes is not None and admin_notes.strip():
                updates["admin_notes"] = admin_notes.strip()
            if catalog_book_id is not None and str(catalog_book_id).strip():
                updates["catalog_book_id"] = str(catalog_book_id).strip()

            result = await self.db['faculty_requisitions'].update_one(
                {"id": req_id},
                {"$set": updates},
            )
            return result.modified_count > 0 or result.matched_count > 0
        except Exception as e:
            logger.error("Update Requisition Status Error: %s", e)
            return False

    async def get_status_counts(self) -> Dict[str, int]:
        """Returns total counts grouped by requisition status."""
        if self.db is None:
            return {s: 0 for s in self.VALID_STATUSES}
        try:
            counts = {s: 0 for s in self.VALID_STATUSES}
            pipeline = [{"$group": {"_id": "$status", "count": {"$sum": 1}}}]
            results = await self.db['faculty_requisitions'].aggregate(pipeline).to_list(length=20)
            for r in results:
                st = r.get("_id")
                if st in counts:
                    counts[st] = r.get("count", 0)
            return counts
        except Exception as e:
            logger.error("Status Counts Error: %s", e)
            return {s: 0 for s in self.VALID_STATUSES}

    async def get_department_requisition_counts(self) -> Dict[str, int]:
        """Aggregates requests by academic department."""
        if self.db is None:
            return {}
        try:
            pipeline = [
                {"$group": {"_id": "$department", "count": {"$sum": 1}}},
                {"$sort": {"count": -1}},
            ]
            results = await self.db['faculty_requisitions'].aggregate(pipeline).to_list(length=20)
            return {r["_id"] or "GENERAL": r["count"] for r in results}
        except Exception as e:
            logger.error("Department Requisition Counts Error: %s", e)
            return {}
