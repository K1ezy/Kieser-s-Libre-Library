"""Back up and remove reading progress without a catalog book or user."""

import argparse
from datetime import datetime, timezone

from bson import json_util
from pymongo import MongoClient

from core.config import settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=3000)
    try:
        db = client[settings.DB_NAME]
        book_ids = {str(row["id"]) for row in db.books.find({}, {"id": 1}) if row.get("id")}
        user_ids = {str(row["id"]) for row in db.users.find({}, {"id": 1}) if row.get("id")}
        orphan_rows = [
            row for row in db.reading_progress.find({})
            if str(row.get("book_id")) not in book_ids
            or str(row.get("user_id")) not in user_ids
        ]
        print(f"Orphan reading-progress records: {len(orphan_rows)}")
        if not args.apply or not orphan_rows:
            return

        backup_dir = settings.BASE_DIR / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"orphan_progress_before_repair_{stamp}.json"
        backup_path.write_text(json_util.dumps(orphan_rows, indent=2), encoding="utf-8")

        removed = 0
        for row in orphan_rows:
            book_exists = db.books.find_one({"id": row.get("book_id")}, {"_id": 1})
            user_exists = db.users.find_one({"id": row.get("user_id")}, {"_id": 1})
            if book_exists and user_exists:
                continue
            removed += db.reading_progress.delete_one({"_id": row["_id"]}).deleted_count
        print(f"Removed: {removed}; backup: {backup_path}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
