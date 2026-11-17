"""Read-only inventory of Libre-Library persistence and referential integrity."""

import json
import sqlite3
from collections import Counter
from pathlib import Path

from pymongo import MongoClient

from core.config import settings


def main() -> None:
    client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=3000)
    try:
        db = client[settings.DB_NAME]
        collections = {
            name: db[name].estimated_document_count()
            for name in sorted(db.list_collection_names())
        }
        books = list(db.books.find({}, {"id": 1, "local_path": 1, "file_signature": 1}))
        book_id_list = [str(book["id"]) for book in books if book.get("id")]
        book_ids = set(book_id_list)
        user_id_list = [
            str(user["id"]) for user in db.users.find({"id": {"$exists": True}}, {"id": 1})
            if user.get("id")
        ]
        user_ids = set(user_id_list)
        root = (settings.BASE_DIR / "data" / "books").resolve()
        folders = {path.name for path in root.iterdir() if path.is_dir()} if root.exists() else set()
        progress = db.reading_progress.find({}, {"user_id": 1, "book_id": 1})
        orphan_book_progress = orphan_user_progress = 0
        progress_keys = []
        for row in progress:
            orphan_book_progress += str(row.get("book_id")) not in book_ids
            orphan_user_progress += str(row.get("user_id")) not in user_ids
            progress_keys.append((str(row.get("user_id")), str(row.get("book_id"))))

        content_extensions = {".pdf", ".epub", ".pptx", ".ppt", ".docx", ".doc", ".txt", ".md"}
        books_without_document = 0
        for book in books:
            book_folder = root / str(book.get("id") or "")
            has_document = bool(book.get("local_path") and Path(book["local_path"]).is_file())
            if not has_document and book_folder.is_dir():
                has_document = any(
                    path.is_file() and path.suffix.lower() in content_extensions
                    for path in book_folder.iterdir()
                )
            books_without_document += not has_document

        sqlite_path = settings.BASE_DIR / "libre_library.db"
        sqlite_integrity = "missing"
        if sqlite_path.exists():
            with sqlite3.connect(sqlite_path) as conn:
                sqlite_integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]

        report = {
            "mongo_database": settings.DB_NAME,
            "collections": collections,
            "books_without_folder": len(book_ids - folders),
            "folders_without_book": len(folders - book_ids),
            "test_folders_without_book": sum(
                name.startswith("test_") for name in folders - book_ids
            ),
            "book_paths_missing": sum(
                bool(book.get("local_path")) and not Path(book["local_path"]).is_file()
                for book in books
            ),
            "book_records_without_local_path": sum(not book.get("local_path") for book in books),
            "books_without_document": books_without_document,
            "duplicate_book_ids": sum(count - 1 for count in Counter(book_id_list).values() if count > 1),
            "duplicate_user_ids": sum(count - 1 for count in Counter(user_id_list).values() if count > 1),
            "duplicate_progress_keys": sum(count - 1 for count in Counter(progress_keys).values() if count > 1),
            "reading_progress_missing_book": orphan_book_progress,
            "reading_progress_missing_user": orphan_user_progress,
            "sqlite_integrity": sqlite_integrity,
            "chroma_directory_exists": (settings.CHROMA_PATH).is_dir(),
        }
        print(json.dumps(report, indent=2, sort_keys=True))
    finally:
        client.close()


if __name__ == "__main__":
    main()
