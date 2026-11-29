"""CSV bulk user import service for Admin Console (Phase 10)."""
from __future__ import annotations

import csv
import io
import re
import secrets
from typing import Any, Dict, List, Optional, Tuple

from core.auth.passwords import validate_password

VALID_IMPORT_ROLES = frozenset({"student", "faculty", "librarian", "admin"})
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _generate_temp_password() -> str:
    """Generate a NIST-compliant 12-character temporary password."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(12))


def parse_bulk_users_csv(csv_text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse and validate CSV rows into user creation records.

    Supported columns (case-insensitive, extra columns ignored):
    - email (required)
    - username (optional, defaults to email local-part)
    - name / full_name (optional, defaults to username)
    - institutional_id / student_id (optional)
    - role (optional, defaults to 'student'; must be student/faculty/librarian/admin)
    - password (optional; if omitted, a random 12-char temporary password is generated)
    """
    cleaned = (csv_text or "").strip()
    if not cleaned:
        return [], ["CSV content is empty."]

    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        return [], ["CSV header row is missing."]

    records: List[Dict[str, Any]] = []
    errors: List[str] = []
    seen_emails: set[str] = set()

    for line_num, raw_row in enumerate(reader, start=2):
        row = {
            (k or "").strip().lower(): (v or "")
            for k, v in raw_row.items()
            if k is not None
        }
        email = row.get("email", "").strip().lower()
        if not email or not _EMAIL_RE.match(email):
            errors.append(f"Row {line_num}: invalid or missing email '{email}'.")
            continue
        if email in seen_emails:
            errors.append(f"Row {line_num}: duplicate email '{email}' in CSV.")
            continue

        username = row.get("username", "").strip() or email.split("@", 1)[0]
        name = row.get("name", "").strip() or row.get("full_name", "").strip() or username
        institutional_id = row.get("institutional_id", "").strip() or row.get("student_id", "").strip()
        role = (row.get("role", "").strip() or "student").lower()
        if role not in VALID_IMPORT_ROLES:
            errors.append(f"Row {line_num}: unsupported role '{role}' (allowed: student, faculty, librarian, admin).")
            continue

        # Preserve exact password characters (NIST 800-63B: do not strip spaces)
        password = row.get("password", "")
        generated = False
        if password:
            try:
                validate_password(password)
            except ValueError as exc:
                errors.append(f"Row {line_num} ({email}): {exc}")
                continue
        else:
            password = _generate_temp_password()
            generated = True

        seen_emails.add(email)
        records.append({
            "email": email,
            "username": username,
            "name": name,
            "institutional_id": institutional_id,
            "role": role,
            "password": password,
            "generated_password": generated,
        })

    return records, errors


async def import_users_from_csv(
    csv_text: str,
    *,
    user_repo: Optional[Any] = None,
) -> Dict[str, Any]:
    """Create validated accounts from CSV text, returning a detailed summary."""
    records, errors = parse_bulk_users_csv(csv_text)
    if user_repo is None:
        from core.database.mongo_manager import mongo_db
        user_repo = mongo_db.users

    created = 0
    skipped = 0
    temp_passwords: List[Dict[str, str]] = []

    for rec in records:
        try:
            existing = await user_repo.get_user_by_email(rec["email"])
            if existing:
                skipped += 1
                errors.append(f"Skipped existing email: {rec['email']}")
                continue

            uid = await user_repo.create_user(
                username=rec["username"],
                email=rec["email"],
                password=rec["password"],
                role=rec["role"],
                institutional_id=rec["institutional_id"] or None,
                name=rec["name"],
            )
            if uid:
                created += 1
                if rec["generated_password"]:
                    temp_passwords.append({
                        "email": rec["email"],
                        "temporary_password": rec["password"],
                    })
            else:
                skipped += 1
                errors.append(f"Could not create account for {rec['email']}.")
        except Exception as exc:
            skipped += 1
            errors.append(f"Error creating {rec['email']}: {exc}")

    return {
        "created": created,
        "skipped": skipped,
        "errors": errors,
        "temporary_passwords": temp_passwords,
    }
