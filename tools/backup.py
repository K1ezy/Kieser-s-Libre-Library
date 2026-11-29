"""Backup and restore utility for Libre-Library MongoDB collections, data/books, and ChromaDB (DB8).

Usage:
    python tools/backup.py --backup
    python tools/backup.py --restore backups/backup_20261129T120000Z
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List

from bson import json_util

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import settings
from core.database.mongo_manager import mongo_db

BACKUP_COLLECTIONS: List[str] = [
    "books",
    "users",
    "reading_progress",
    "annotations",
    "book_loans",
    "loans",
    "attendance_logs",
    "faculty_requisitions",
    "requisitions",
    "tasks",
    "decks",
    "chats",
    "chat_history",
    "user_favorites",
    "system_settings",
    "schema_migrations",
]


async def create_backup(db: Any, output_root: Path, *, include_files: bool = True) -> Path:
    """Dump MongoDB collections to BSON-extended JSON and optionally archive books & ChromaDB."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = output_root / f"backup_{stamp}"
    mongo_dir = dest / "mongo"
    mongo_dir.mkdir(parents=True, exist_ok=True)

    counts: Dict[str, int] = {}
    existing = set(await db.list_collection_names()) if hasattr(db, "list_collection_names") else set(BACKUP_COLLECTIONS)
    for name in BACKUP_COLLECTIONS:
        if name not in existing:
            continue
        docs = await db[name].find({}).to_list(length=100000)
        (mongo_dir / f"{name}.json").write_text(
            json_util.dumps(docs, indent=2),
            encoding="utf-8",
        )
        counts[name] = len(docs)

    copied_dirs: List[str] = []
    if include_files:
        for label, src in (("books", settings.BOOKS_INFO_DIR), ("chroma_db", settings.CHROMA_PATH)):
            if src.exists():
                shutil.copytree(src, dest / "files" / label, dirs_exist_ok=True)
                copied_dirs.append(label)

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "db_name": settings.DB_NAME,
        "collections": counts,
        "files": copied_dirs,
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return dest


async def restore_backup(db: Any, backup_dir: Path, *, restore_files: bool = False) -> Dict[str, int]:
    """Restore collections from a backup directory into ``db``."""
    mongo_dir = backup_dir / "mongo"
    if not mongo_dir.exists():
        raise FileNotFoundError(f"Backup mongo directory not found: {mongo_dir}")

    restored: Dict[str, int] = {}
    for json_file in sorted(mongo_dir.glob("*.json")):
        coll_name = json_file.stem
        docs = json_util.loads(json_file.read_text(encoding="utf-8"))
        if not docs:
            restored[coll_name] = 0
            continue
        await db[coll_name].delete_many({})
        await db[coll_name].insert_many(docs)
        restored[coll_name] = len(docs)

    if restore_files:
        files_root = backup_dir / "files"
        for label, target in (("books", settings.BOOKS_INFO_DIR), ("chroma_db", settings.CHROMA_PATH)):
            src = files_root / label
            if src.exists():
                shutil.copytree(src, target, dirs_exist_ok=True)

    return restored


async def _cli() -> int:
    parser = argparse.ArgumentParser(description="Libre-Library Backup & Restore Utility")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--backup", action="store_true", help="Create a timestamped backup")
    group.add_argument("--restore", type=Path, help="Restore from a backup directory")
    parser.add_argument("--output-dir", type=Path, default=settings.BASE_DIR / "backups")
    parser.add_argument("--skip-files", action="store_true", help="Only back up or restore MongoDB JSON")
    args = parser.parse_args()

    await mongo_db.initialize()
    if mongo_db.db is None:
        print("Error: Could not connect to MongoDB.")
        return 1

    try:
        if args.backup:
            out = await create_backup(mongo_db.db, args.output_dir, include_files=not args.skip_files)
            print(f"Backup created at: {out}")
        else:
            counts = await restore_backup(mongo_db.db, args.restore, restore_files=not args.skip_files)
            print(f"Restored collections: {counts}")
        return 0
    finally:
        await mongo_db.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_cli()))
