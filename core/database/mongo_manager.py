import asyncio
import logging
import re
from datetime import datetime
from typing import Optional, List, Dict, Any
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

STRICT_ID_REGEX = re.compile(r"^\d{2}-\d{5}$")

from core.config import settings
from core.database.repositories import (
    BookRepository,
    ChatRepository,
    PlannerRepository,
    ProgressRepository,
    UserRepository,
    AttendanceRepository,
    RequisitionRepository,
    AnnotationRepository,
    CirculationRepository,
    LibraryOperationsRepository,
    SyllabusRepository,
    TelemetryRepository,
)

logger = logging.getLogger("TARS_DB")

class MongoManager:
    """
    Modular Facade and Connection Coordinator for Libre-Library MongoDB.
    
    Delegates domain-specific persistence to focused repositories:
      - books: BookRepository (catalog, metadata, search, shelves, favorites)
      - chats: ChatRepository (messages, sessions, temporal history)
      - planner: PlannerRepository (tasks, schedules, flashcard decks)
      - progress: ProgressRepository (reading position, book summaries, system settings)
      - users: UserRepository (accounts, authentication, profiles, diagnostics)
      - attendance: AttendanceRepository (QR check-in/out, entrance logs, foot traffic)
      - requisitions: RequisitionRepository (faculty curriculum book requests, tracking)
      - annotations: AnnotationRepository (highlights, sticky notes, quotes, exports)
      - syllabus: SyllabusRepository (course codes, curricular alignments, scoped RAG)
    """

    def __init__(self):
        self.client: Optional[AsyncIOMotorClient] = None
        self.db: Optional[AsyncIOMotorDatabase] = None
        self.collection = None
        self._covers_task: Optional[asyncio.Task] = None

        # Domain Repositories
        self.books = BookRepository()
        self.chats = ChatRepository()
        self.chat = self.chats
        self.planner = PlannerRepository()
        self.progress = ProgressRepository()
        self.users = UserRepository()
        self.attendance = AttendanceRepository()
        self.requisitions = RequisitionRepository()
        self.annotations = AnnotationRepository()
        self.circulation = CirculationRepository()
        self.operations = LibraryOperationsRepository(None)
        self.syllabus = SyllabusRepository(None)
        self.telemetry = TelemetryRepository()

    async def initialize(self):
        """Connects to MongoDB, configures optimized query indexes, and binds repositories."""
        if self.client is not None:
            await self.close()
        try:
            self.client = AsyncIOMotorClient(
                settings.MONGO_URI,
                minPoolSize=5,
                maxPoolSize=50,
                maxIdleTimeMS=45000,
                connectTimeoutMS=5000,
                serverSelectionTimeoutMS=3000
            )
            self.db = self.client[settings.DB_NAME]
            self.collection = self.db["chat_history"]

            # Bind database to domain repositories
            self.books.set_db(self.db)
            self.chats.set_db(self.db)
            self.planner.set_db(self.db)
            self.progress.set_db(self.db)
            self.users.set_db(self.db)
            self.attendance.set_db(self.db)
            self.requisitions.set_db(self.db)
            self.annotations.set_db(self.db)
            self.circulation.set_db(self.db)
            self.operations = LibraryOperationsRepository(self.db)
            await self.operations.ensure_indexes()
            self.syllabus.set_db(self.db)
            self.telemetry.set_db(self.db)

            # Confirm connection
            await self.client.admin.command('ping')
            logger.info("MongoDB connection established successfully.")

            # Optimized Indexes for high-speed queries (redundant ascending duplicates removed per DB4)
            try:
                await self.collection.create_index([("session_id", 1), ("timestamp", -1)])
                await self.db['books'].create_index("id", unique=True)
                await self.db['books'].create_index([("added_at", -1)])
                await self.db['books'].create_index("title")
                await self.db['books'].create_index([("title", 1), ("display_author", 1)])
                await self.db['books'].create_index([("file_type", 1), ("added_at", -1)])
                await self.db['books'].create_index([("display_author", 1), ("added_at", -1)])
                await self.db['books'].create_index("shelves")
                await self.db['books'].create_index("subjects")
                await self.db['books'].create_index("course_codes")
                await self.db['chats'].create_index("id", unique=True)
                await self.db['chats'].create_index([("user_id", 1), ("timestamp", -1)])
                await self.db['chats'].create_index([("timestamp", -1)])
                await self.db['tasks'].create_index("id", unique=True)
                await self.db['tasks'].create_index([("user_id", 1), ("created_at", -1)])
                await self.db['tasks'].create_index([("created_at", -1)])
                await self.db['planner'].create_index("id", unique=True)
                await self.db['planner'].create_index([("created_at", -1)])
                await self.db['reading_progress'].create_index([("user_id", 1), ("book_id", 1)], unique=True)
                await self.db['reading_progress'].create_index([("user_id", 1), ("last_read_at", -1)])
                await self.db['system_settings'].create_index("key", unique=True)

                # 1. Clean up explicit None/empty string values on legacy user documents so sparse unique indexes succeed
                await self.db["users"].update_many(
                    {"institutional_id": {"$in": [None, ""]}},
                    {"$unset": {"institutional_id": ""}}
                )
                await self.db["users"].update_many(
                    {"student_id": {"$in": [None, ""]}},
                    {"$unset": {"student_id": ""}}
                )

                # 2. Drop legacy non-unique indexes if they exist to prevent IndexOptionsConflict
                try:
                    existing_indexes = await self.db["users"].index_information()
                    for idx_name in ("student_id_1", "institutional_id_1", "student_id", "institutional_id", "username_1", "username"):
                        if idx_name in existing_indexes:
                            idx_info = existing_indexes[idx_name]
                            if not idx_info.get("unique", False):
                                logger.info(f"Dropping legacy non-unique index on users: {idx_name}")
                                await self.db["users"].drop_index(idx_name)
                except Exception as drop_err:
                    logger.warning(f"Index migration check notice: {drop_err}")

                # 3. Enforce unique indexes for user accounts
                for idx_spec, idx_kwargs in [
                    ([("email", 1)], {"unique": True, "sparse": True, "name": "email_1"}),
                    ([("username", 1)], {"unique": True, "sparse": True, "name": "username_1"}),
                    ([("institutional_id", 1)], {"unique": True, "sparse": True, "name": "institutional_id_1"}),
                    ([("student_id", 1)], {"unique": True, "sparse": True, "name": "student_id_1"}),
                    ("id", {"unique": True, "sparse": True}),
                    ("type", {}),
                    ([("email", 1), ("type", 1)], {}),
                    ([("id", 1), ("type", 1)], {}),
                ]:
                    try:
                        await self.db['users'].create_index(idx_spec, **idx_kwargs)
                    except Exception as u_idx_err:
                        logger.warning(f"User index notice for {idx_spec}: {u_idx_err}")

                # 4. Counters collection safe annual sequence seeding
                await self._seed_user_counters()

                await self.db['decks'].create_index("id", unique=True, sparse=True)
                await self.db['decks'].create_index("task_id")
                await self.db['attendance_logs'].create_index("id", unique=True, sparse=True)
                await self.db['attendance_logs'].create_index([("student_id", 1), ("date_str", 1), ("status", 1)])
                await self.db['attendance_logs'].create_index([("institutional_id", 1), ("date_str", 1), ("status", 1)])
                await self.db['attendance_logs'].create_index([("date_str", -1), ("program", 1), ("timestamp_in", -1)])
                await self.db['attendance_logs'].create_index([("date_str", 1), ("timestamp_in", -1)])
                await self.db['attendance_logs'].create_index([("user_id", 1), ("timestamp_in", -1)])
                await self.db['attendance_logs'].create_index([("timestamp_in", -1)])
                await self.db['faculty_requisitions'].create_index("id", unique=True, sparse=True)
                await self.db['faculty_requisitions'].create_index([("faculty_id", 1), ("created_at", -1)])
                await self.db['faculty_requisitions'].create_index("status")
                await self.db['faculty_requisitions'].create_index([("status", 1), ("created_at", -1)])
                await self.db['faculty_requisitions'].create_index([("upvote_count", -1), ("created_at", -1)])
                await self.db['faculty_requisitions'].create_index([("requester_role", 1), ("created_at", -1)])
                await self.db['annotations'].create_index("id", unique=True)
                await self.db['annotations'].create_index([("user_id", 1), ("book_id", 1), ("created_at", -1)])
                await self.db['user_favorites'].create_index([("user_id", 1), ("book_id", 1)], unique=True)
                await self.db['user_activity_history'].create_index(
                    [("account_key", 1), ("activity_date", 1)], unique=True
                )
                await self.db['user_activity_history'].create_index("user_ids")
                await self.db['book_loans'].create_index("id", unique=True, sparse=True)
                await self.db['book_loans'].create_index("loan_id", unique=True, sparse=True)
                await self.db['book_loans'].create_index([("user_id", 1), ("status", 1)])
                await self.db['book_loans'].create_index([("user_id", 1), ("status", 1), ("due_date", 1)])
                await self.db['book_loans'].create_index([("status", 1), ("created_at", -1)])
                await self.db['book_loans'].create_index([("book_id", 1), ("status", 1)])
                await self.db['book_loans'].create_index([("due_date", 1)])
                await self.db['book_loans'].create_index([("borrower_role", 1), ("status", 1)])
                from core.auth.rate_limit import login_throttle
                await login_throttle.ensure_indexes(self.db)
                from core.database.migrations import run_migrations
                await run_migrations(self.db)
                await self.users.normalize_existing_users()
                self._covers_task = asyncio.create_task(self._ensure_covers_background())
            except Exception as idx_err:
                logger.warning(f"Index creation notice: {idx_err}")

        except Exception as e:
            logger.error(f"MongoDB Connection Failed: {e}")

    async def close(self):
        """Gracefully cancels pending background tasks and disconnects MongoDB client."""
        if self._covers_task and not self._covers_task.done():
            self._covers_task.cancel()
            try:
                await self._covers_task
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.debug(f"Cover task cancellation notice: {e}")
        if self.client:
            self.client.close()
            self.client = None
            self.db = None

    async def _ensure_covers_background(self):
        """Asynchronously checks and generates missing covers in background without blocking startup."""
        try:
            from core.utils.cover_manager import cover_manager
            await cover_manager.batch_generate_missing_covers(sync_mongodb=True)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug(f"Background cover check notice: {e}")

    # =========================================================================
    # 📚 BOOK DELEGATE METHODS (Backwards-compatible API)
    # =========================================================================
    async def get_total_book_count(self) -> int:
        return await self.books.get_total_book_count()

    async def get_recent_books(self, limit: int = 5) -> List[Dict[str, Any]]:
        return await self.books.get_recent_books(limit=limit)

    async def search_books(self, query: str, limit: int = 20, projection: Optional[Dict[str, int]] = None) -> List[Dict[str, Any]]:
        return await self.books.search_books(query=query, limit=limit, projection=projection)

    async def get_all_books(self, *args, **kwargs) -> List[Dict[str, Any]]:
        return await self.books.get_all_books(*args, **kwargs)

    async def get_books_page(self, *args, **kwargs) -> Dict[str, Any]:
        return await self.books.get_books_page(*args, **kwargs)

    async def get_catalog_facets(self) -> Dict[str, List[str]]:
        return await self.books.get_catalog_facets()

    async def get_catalog_format_counts(self) -> Dict[str, int]:
        return await self.books.get_catalog_format_counts()

    async def get_book_by_id(self, book_id: str) -> Optional[Dict[str, Any]]:
        return await self.books.get_book_by_id(book_id)

    async def get_book_details(self, book_id: str) -> Optional[Dict[str, Any]]:
        return await self.books.get_book_details(book_id)

    async def get_books_by_ids(self, book_ids: List[str], projection: Optional[Dict[str, int]] = None) -> Dict[str, Dict[str, Any]]:
        return await self.books.get_books_by_ids(book_ids, projection=projection)

    async def add_book_metadata(self, book_data: dict) -> bool:
        return await self.books.add_book_metadata(book_data)

    async def update_book_metadata(self, book_id: str, updates: Dict[str, Any]) -> bool:
        return await self.books.update_book_metadata(book_id, updates)

    async def delete_book(self, book_id: str) -> bool:
        return await self.books.delete_book(book_id)

    def format_added_date(self, added_at: Any) -> str:
        return self.books.format_added_date(added_at)

    def resolve_document_path(self, book_id: str, book_doc: Optional[dict] = None) -> Optional[str]:
        return self.books.resolve_document_path(book_id, book_doc)

    async def get_library_inventory_summary(self, limit: int = 30, focus_book_id: Optional[str] = None) -> str:
        return await self.books.get_library_inventory_summary(limit=limit, focus_book_id=focus_book_id)

    async def update_book_shelves(self, book_id: str, shelves: List[str]) -> bool:
        return await self.books.update_book_shelves(book_id, shelves)

    async def update_book_reading_status(self, book_id: str, status: str) -> bool:
        return await self.books.update_book_reading_status(book_id, status)

    async def get_or_resolve_page_count(self, book_id: str, book_doc: Optional[dict] = None) -> int:
        return await self.books.get_or_resolve_page_count(book_id, book_doc)

    async def get_all_shelves(self) -> List[str]:
        return await self.books.get_all_shelves()

    # =========================================================================
    # 💬 CHAT DELEGATE METHODS
    # =========================================================================
    async def get_recent_history(self, session_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        return await self.chats.get_recent_history(session_id, limit=limit)

    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        citations: Optional[List[Dict[str, Any]]] = None,
        book_id: Optional[str] = None
    ):
        await self.chats.add_message(session_id, role, content, citations=citations, book_id=book_id)

    async def add_message_to_session(self, session_id: str, role: str, content: str):
        await self.chats.add_message_to_session(session_id, role, content)

    async def save_chat_metadata(self, session_id: str, title: str, book_id: Optional[str] = None, book_title: Optional[str] = None, user_id: Optional[str] = None):
        await self.chats.save_chat_metadata(session_id, title, book_id, book_title, user_id)

    async def get_chat_sessions(self, limit: int = 50, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return await self.chats.get_chat_sessions(limit=limit, user_id=user_id)

    async def get_session_message_count(self, session_id: str) -> int:
        return await self.chats.get_session_message_count(session_id)

    async def delete_chat_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        return await self.chats.delete_chat_session(session_id, user_id=user_id)

    async def get_full_session_messages(self, session_id: str) -> List[Dict[str, Any]]:
        return await self.chats.get_full_session_messages(session_id)

    # =========================================================================
    # 📅 PLANNER & FLASHCARD DELEGATE METHODS
    # =========================================================================
    async def add_task(self, title: str, user_id: Optional[str] = None, due_date: str = "", priority: str = "medium", subject: str = "", linked_book_id: Optional[str] = None, linked_book_title: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return await self.planner.add_task(title, user_id, due_date, priority, subject, linked_book_id, linked_book_title)

    async def get_tasks(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return await self.planner.get_tasks(user_id)

    async def toggle_task_status(self, task_id: str, completed: Optional[bool] = None) -> bool:
        return await self.planner.toggle_task_status(task_id, completed)

    async def update_task_status(self, task_id: str, new_status: str) -> bool:
        return await self.planner.update_task_status(task_id, new_status)

    async def delete_task(self, task_id: str) -> bool:
        return await self.planner.delete_task(task_id)

    async def save_deck(
        self,
        task_id: str,
        source_file: str,
        cards: list,
        *,
        coverage: Optional[dict] = None,
        source_book_id: Optional[str] = None,
    ) -> bool:
        return await self.planner.save_deck(
            task_id, source_file, cards, coverage=coverage, source_book_id=source_book_id
        )

    async def save_quiz(
        self,
        task_id: str,
        source_file: str,
        questions: list,
        *,
        requested_count: int,
        coverage: Optional[dict] = None,
        source_book_id: Optional[str] = None,
    ) -> bool:
        return await self.planner.save_quiz(
            task_id,
            source_file,
            questions,
            requested_count=requested_count,
            coverage=coverage,
            source_book_id=source_book_id,
        )

    async def record_quiz_score(self, task_id: str, correct: int, total: int) -> bool:
        return await self.planner.record_quiz_score(task_id, correct, total)

    async def get_deck(self, task_id: str) -> Optional[Dict[str, Any]]:
        return await self.planner.get_deck(task_id)

    async def get_decks_for_tasks(self, task_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        return await self.planner.get_decks_for_tasks(task_ids)

    async def delete_deck(self, task_id: str):
        await self.planner.delete_deck(task_id)

    # =========================================================================
    # 📖 READING PROGRESS & SETTINGS DELEGATE METHODS
    # =========================================================================
    async def save_reading_progress(
        self,
        user_id: str,
        book_id: str,
        current_page: int = 1,
        total_pages: int = 1,
        status: str = "reading",
        cfi: Optional[str] = None,
        client_timestamp: Optional[float] = None,
        progress_percent: Optional[float] = None,
        theme: Optional[str] = None,
        font_size: Optional[int] = None,
        font_family: Optional[str] = None,
        line_height: Optional[float] = None,
        viewed_pages: Optional[List[int]] = None,
    ) -> bool:
        return await self.progress.save_reading_progress(
            user_id, book_id, current_page, total_pages, status,
            cfi=cfi, client_timestamp=client_timestamp, progress_percent=progress_percent,
            theme=theme, font_size=font_size, font_family=font_family, line_height=line_height,
            viewed_pages=viewed_pages,
        )

    async def get_reader_preferences(self, user_id: str) -> Dict[str, Any]:
        return await self.progress.get_reader_preferences(user_id)

    async def save_reader_preferences(self, user_id: str, updates: Dict[str, Any]) -> bool:
        return await self.progress.save_reader_preferences(user_id, updates)

    async def get_reading_progress(self, user_id: str, book_id: str) -> Optional[Dict[str, Any]]:
        return await self.progress.get_reading_progress(user_id, book_id)

    async def get_reading_history(self, user_id: str, limit: int = 1000) -> List[Dict[str, Any]]:
        return await self.progress.get_reading_history(user_id, limit=limit)

    async def save_book_summary(self, book_id: str, summary_text: str) -> bool:
        return await self.progress.save_book_summary(book_id, summary_text)

    async def get_system_settings(self) -> Dict[str, Any]:
        return await self.progress.get_system_settings()

    async def save_system_settings(self, updates: Dict[str, Any]) -> bool:
        return await self.progress.save_system_settings(updates)

    # =========================================================================
    # 👤 USER & AUTHENTICATION DELEGATE METHODS
    # =========================================================================
    async def get_user_profile(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        return await self.users.get_user_profile(user_id)

    async def update_user_profile(
        self,
        user_id: Optional[str],
        name: str,
        bio: str,
        headline: Optional[str] = None,
        institutional_id: Optional[str] = None,
        student_id: Optional[str] = None,
        program: Optional[str] = None,
        year_level: Optional[str] = None,
        department: Optional[str] = None,
        branch: Optional[str] = None,
        address: Optional[str] = None,
        avatar_url: Optional[str] = None,
        cover_url: Optional[str] = None
    ) -> bool:
        return await self.users.update_user_profile(
            user_id, name, bio,
            headline=headline,
            institutional_id=institutional_id,
            student_id=student_id,
            program=program,
            year_level=year_level,
            department=department,
            branch=branch,
            address=address,
            avatar_url=avatar_url,
            cover_url=cover_url
        )

    async def update_user_media(
        self,
        user_id: str,
        avatar_url: Optional[str] = None,
        cover_url: Optional[str] = None,
        id_front_url: Optional[str] = None,
        id_back_url: Optional[str] = None,
    ) -> bool:
        return await self.users.update_user_media(
            user_id,
            avatar_url=avatar_url,
            cover_url=cover_url,
            id_front_url=id_front_url,
            id_back_url=id_back_url,
        )

    async def get_total_user_count(self) -> int:
        return await self.users.get_total_user_count()

    async def get_library_stats(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        return await self.users.get_library_stats(user_id)

    async def update_user_role(self, user_id: str, new_role: str) -> bool:
        return await self.users.update_user_role(user_id, new_role)

    async def delete_user_by_id(self, user_id: str) -> bool:
        return await self.users.delete_user_by_id(user_id)

    async def get_system_diagnostics(self) -> Dict[str, Any]:
        return await self.users.get_system_diagnostics()

    async def create_user(
        self,
        username: str,
        email: str,
        hashed_password: str,
        role: str = "student",
        **kwargs
    ) -> Optional[Dict[str, Any]]:
        return await self.users.create_user(username, email, hashed_password, role, **kwargs)

    async def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        return await self.users.get_user_by_email(email)

    async def get_user_by_identifier(self, identifier: str) -> Optional[Dict[str, Any]]:
        return await self.users.get_user_by_identifier(identifier)

    async def get_users_by_identifier(self, identifier: str) -> List[Dict[str, Any]]:
        return await self.users.get_users_by_identifier(identifier)

    async def update_user_last_login(self, user_id: str):
        await self.users.update_user_last_login(user_id)

    async def get_all_users(self) -> List[Dict[str, Any]]:
        return await self.users.get_all_users()

    async def normalize_existing_users(self):
        await self.users.normalize_existing_users()

    async def get_user_reading_list(self, user_id: str, limit: int = 8) -> List[Dict[str, Any]]:
        return await self.users.get_user_reading_list(user_id, limit=limit)

    async def get_user_favorites(self, limit: int = 8) -> List[Dict[str, Any]]:
        return await self.users.get_user_favorites(limit=limit)

    async def change_user_password(self, user_id: str, old_pwd: str, new_pwd: str) -> tuple:
        return await self.users.change_user_password(user_id, old_pwd, new_pwd)

    async def update_user_preferences(self, user_id: str, prefs: Dict[str, Any]) -> bool:
        return await self.users.update_user_preferences(user_id, prefs)

    async def get_user_preferences(self, user_id: str) -> Dict[str, Any]:
        return await self.users.get_user_preferences(user_id)

    async def generate_next_user_id(self, year: Optional[int] = None) -> str:
        return await self.users.generate_next_user_id(year=year)

    async def authenticate_user(self, identifier: str, password: str, *, client_ip: str = "") -> Dict[str, Any]:
        return await self.users.authenticate_user(identifier, password, client_ip=client_ip)

    async def _seed_user_counters(self) -> None:
        """
        Scans existing users for valid YY-NNNNN IDs and guarantees the counter for each
        year is at least equal to the highest existing sequence number (minimum 127 for '23').
        """
        if self.db is None:
            return
        highest_by_year: Dict[str, int] = {"23": 127}

        try:
            cursor = self.db["users"].find(
                {}, {"institutional_id": 1, "student_id": 1}
            )
            async for doc in cursor:
                for field in ("institutional_id", "student_id"):
                    val = doc.get(field)
                    if isinstance(val, str) and STRICT_ID_REGEX.match(val):
                        yy, seq_str = val.split("-")
                        seq_num = int(seq_str)
                        if seq_num > highest_by_year.get(yy, 0):
                            highest_by_year[yy] = seq_num

            # Ensure current calendar year counter document exists (starts at 0 if no accounts yet)
            current_yy = f"{datetime.now().year % 100:02d}"
            highest_by_year.setdefault(current_yy, 0)

            for yy, min_seq in highest_by_year.items():
                counter_id = f"user_seq_{yy}"
                # Ensure document exists
                await self.db["counters"].update_one(
                    {"_id": counter_id},
                    {"$setOnInsert": {"year": yy, "seq": min_seq}},
                    upsert=True,
                )
                # If the existing counter is lower than min_seq, bump it safely
                await self.db["counters"].update_one(
                    {"_id": counter_id, "seq": {"$lt": min_seq}},
                    {"$set": {"seq": min_seq}},
                )
        except Exception as seed_err:
            logger.warning(f"Error seeding user counters: {seed_err}")

    # =========================================================================
    # 🎫 ATTENDANCE DELEGATE METHODS (QR-Code Visitor Tracking)
    # =========================================================================
    async def record_attendance_scan(
        self,
        identifier: str,
        name: str = "",
        program: str = "",
        purpose: str = "Study / Review",
        user_id: Optional[str] = None,
        year_level: str = "",
        purpose_attained: str = "Yes",
        remarks: str = "",
        operator_role: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        return await self.attendance.record_scan(
            identifier, name, program, purpose, user_id,
            year_level=year_level, purpose_attained=purpose_attained, remarks=remarks,
            operator_role=operator_role, operator_id=operator_id
        )

    async def get_user_today_attendance(
        self,
        identifier: Optional[str] = None,
        user_id: Optional[str] = None,
        date_str: Optional[str] = None
    ) -> Dict[str, Any]:
        return await self.attendance.get_user_today_attendance(
            identifier=identifier, user_id=user_id, date_str=date_str
        )

    async def get_user_visit_history(
        self, user_id: str, identifier: Optional[str] = None, limit: int = 30
    ) -> List[Dict[str, Any]]:
        return await self.attendance.get_user_visit_history(
            user_id=user_id, identifier=identifier, limit=limit
        )

    def export_fmlibs009_csv(
        self,
        logs: List[Dict[str, Any]],
        date_str: Optional[str] = None,
        program: Optional[str] = None
    ) -> str:
        return self.attendance.generate_fmlibs009_csv(logs, date_str, program)

    async def get_today_attendance_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        return await self.attendance.get_today_logs(limit=limit)

    async def get_filtered_attendance_logs(
        self,
        date_str: Optional[str] = None,
        program: Optional[str] = None,
        limit: int = 300
    ) -> List[Dict[str, Any]]:
        return await self.attendance.get_logs_filtered(date_str, program, limit=limit)

    async def get_active_checked_in_count(self) -> int:
        return await self.attendance.get_active_checked_in_count()

    async def get_total_visitors_count(self) -> int:
        return await self.attendance.get_total_visitors_count()

    async def get_program_attendance_distribution(self, days: Optional[int] = 30) -> Dict[str, int]:
        return await self.attendance.get_program_distribution(days=days)

    async def get_hourly_attendance_distribution(self, days: Optional[int] = 7) -> Dict[int, int]:
        return await self.attendance.get_hourly_distribution(days=days)

    async def get_purpose_attendance_distribution(self, days: Optional[int] = None) -> Dict[str, int]:
        return await self.attendance.get_purpose_distribution(days=days)

    async def get_attendance_live_metrics(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        return await self.attendance.get_live_metrics(date_str=date_str)

    # =========================================================================
    # 📑 REQUISITION DELEGATE METHODS (Student Book Requests & Faculty FM-LIBS-002)
    # =========================================================================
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
        return await self.requisitions.create_requisition(
            faculty_id, faculty_name, email, department, book_title,
            author, course_code, course_title, edition_year, isbn, urgency, justification,
            publisher=publisher, copyright_date=copyright_date, price=price, copies=copies,
            college=college, requester_role=requester_role, requested_format=requested_format,
        )

    def export_fmlibs002_csv(self, requisitions: List[Dict[str, Any]]) -> str:
        return self.requisitions.generate_fmlibs002_csv(requisitions)

    async def get_requisitions(
        self,
        faculty_id: Optional[str] = None,
        status: Optional[str] = None,
        requester_role: Optional[str] = None,
        requested_format: Optional[str] = None,
        sort_by: str = "newest",
        limit: int = 150,
    ) -> List[Dict[str, Any]]:
        return await self.requisitions.get_requisitions(
            faculty_id=faculty_id,
            status=status,
            requester_role=requester_role,
            requested_format=requested_format,
            sort_by=sort_by,
            limit=limit,
        )

    async def count_user_pending_requisitions(self, user_id: str) -> int:
        return await self.requisitions.count_user_pending(user_id)

    async def toggle_requisition_upvote(self, req_id: str, user_id: str) -> Dict[str, Any]:
        return await self.requisitions.toggle_upvote(req_id, user_id)

    async def cancel_requisition(self, req_id: str, user_id: str) -> Dict[str, Any]:
        return await self.requisitions.cancel_requisition(req_id, user_id)

    async def find_requisition_duplicates(self, title: str, limit: int = 3) -> Dict[str, List[Dict[str, Any]]]:
        return await self.requisitions.find_duplicate_matches(title, limit=limit)

    async def update_requisition_status(
        self,
        req_id: str,
        new_status: str,
        admin_notes: str = "",
        catalog_book_id: Optional[str] = None,
    ) -> bool:
        return await self.requisitions.update_status(req_id, new_status, admin_notes, catalog_book_id)

    async def get_requisition_status_counts(self) -> Dict[str, int]:
        return await self.requisitions.get_status_counts()

    async def get_department_requisition_counts(self) -> Dict[str, int]:
        return await self.requisitions.get_department_requisition_counts()

    async def mirror_telemetry_history(
        self, user_id: str, account_key: str, daily_rows: List[Dict[str, Any]]
    ) -> int:
        return await self.telemetry.mirror_daily_rows(
            user_id=user_id, account_key=account_key, daily_rows=daily_rows
        )

    async def fetch_telemetry_history(self, user_id: str, account_key: str = "") -> List[Dict[str, Any]]:
        return await self.telemetry.fetch_history(user_id=user_id, account_key=account_key)

    # =========================================================================
    # 🖍️ INTERACTIVE ANNOTATIONS & HIGHLIGHTS DELEGATE METHODS
    # =========================================================================
    async def create_annotation(
        self,
        user_id: str,
        book_id: str,
        selected_text: str,
        color: str = "yellow",
        cfi_range: Optional[str] = None,
        page_number: Optional[int] = 1,
        rects: Optional[List[Dict[str, Any]]] = None,
        note: Optional[str] = ""
    ) -> Dict[str, Any]:
        return await self.annotations.create_annotation(
            user_id=user_id, book_id=book_id, selected_text=selected_text,
            color=color, cfi_range=cfi_range, page_number=page_number, rects=rects, note=note
        )

    async def get_book_annotations(self, user_id: str, book_id: str) -> List[Dict[str, Any]]:
        return await self.annotations.get_book_annotations(user_id, book_id)

    async def get_annotation(self, annotation_id: str) -> Optional[Dict[str, Any]]:
        return await self.annotations.get_annotation(annotation_id)

    async def update_annotation(self, annotation_id: str, updates: Dict[str, Any], user_id: Optional[str] = None) -> bool:
        return await self.annotations.update_annotation(annotation_id, updates, user_id=user_id)

    async def delete_annotation(self, annotation_id: str, user_id: Optional[str] = None) -> bool:
        return await self.annotations.delete_annotation(annotation_id, user_id=user_id)

    def generate_annotations_markdown(self, annotations: List[Dict[str, Any]], book_title: str = "Document") -> str:
        return self.annotations.generate_markdown_export(annotations, book_title=book_title)

    # =========================================================================
    # ⭐ USER FAVORITES DELEGATE METHODS
    # =========================================================================
    async def toggle_book_favorite(self, book_id: str, user_id: Optional[str] = None) -> bool:
        return await self.books.toggle_book_favorite(book_id, user_id=user_id)

    async def get_user_favorite_book_ids(self, user_id: str) -> List[str]:
        return await self.users.get_user_favorite_book_ids(user_id)

    async def is_book_favorited(self, user_id: str, book_id: str) -> bool:
        return await self.users.is_book_favorited(user_id, book_id)

    async def get_favorite_books(self, user_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        return await self.users.get_user_favorites(user_id=user_id, limit=limit)

    # =========================================================================
    # 📖 PHYSICAL BOOK BORROWING & CIRCULATION DELEGATE METHODS
    # =========================================================================
    async def borrow_book(
        self,
        user_id: str,
        book_id: str,
        custom_days: Optional[int] = None,
        notes: str = ""
    ) -> Dict[str, Any]:
        return await self.circulation.borrow_book(
            user_id=user_id, book_id=book_id, custom_days=custom_days, notes=notes
        )

    async def return_book(self, loan_id: str, notes: str = "") -> Dict[str, Any]:
        return await self.circulation.return_book(loan_id=loan_id, notes=notes)

    async def renew_loan(
        self,
        loan_id: str,
        extension_days: int = 15,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        return await self.circulation.renew_loan(
            loan_id=loan_id, extension_days=extension_days, user_id=user_id
        )

    async def get_user_active_loans(self, user_id: str) -> List[Dict[str, Any]]:
        return await self.circulation.get_user_active_loans(user_id=user_id)

    async def get_user_loan_history(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        return await self.circulation.get_user_loan_history(user_id=user_id, limit=limit)

    async def get_all_loans(
        self,
        status: Optional[str] = None,
        role: Optional[str] = None,
        limit: int = 150
    ) -> List[Dict[str, Any]]:
        return await self.circulation.get_all_loans(status=status, role=role, limit=limit)

    async def get_circulation_stats(self) -> Dict[str, Any]:
        return await self.circulation.get_circulation_stats()

# Global Singleton Instance
mongo_db = MongoManager()
