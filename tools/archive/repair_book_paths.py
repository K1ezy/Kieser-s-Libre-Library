"""Repair catalog paths after moving the workspace; dry-run unless --apply is given."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

from bson import json_util
from pymongo import MongoClient

from core.config import settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    books_root = (settings.BASE_DIR / "data" / "books").resolve()
    client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=3000)
    collection = client[settings.DB_NAME]["books"]
    repairs = []
    unresolved = []
    try:
        for book in collection.find({"local_path": {"$exists": True, "$nin": ["", None]}}):
            old_path = Path(book["local_path"])
            if old_path.is_file():
                continue
            book_id = str(book.get("id") or "")
            candidate = (books_root / book_id / old_path.name).resolve()
            if (not book_id or candidate.parent != (books_root / book_id).resolve()
                    or not candidate.is_relative_to(books_root) or not candidate.is_file()):
                unresolved.append(book_id)
                continue
            repairs.append((book, candidate))

        print(f"Resolvable stale paths: {len(repairs)}; unresolved: {len(unresolved)}")
        if unresolved:
            print("No changes made. Resolve missing files before applying.")
            return
        if not args.apply or not repairs:
            return

        backup_dir = settings.BASE_DIR / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"book_paths_before_repair_{stamp}.json"
        backup_path.write_text(
            json_util.dumps([book for book, _ in repairs], indent=2), encoding="utf-8"
        )
        updated = 0
        for book, candidate in repairs:
            result = collection.update_one(
                {"_id": book["_id"], "local_path": book["local_path"]},
                {"$set": {"local_path": str(candidate)}},
            )
            updated += result.modified_count
        print(f"Updated: {updated}; backup: {backup_path}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
