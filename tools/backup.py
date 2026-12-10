"""Backup and restore utility for Libre-Library MongoDB collections, files, private IDs, uploads, and SQLite telemetry.

Usage:
    python tools/backup.py --backup
    python tools/backup.py --restore backups/backup_20261129T120000Z
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from typing import Any, Dict, List, Optional
import uuid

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
    "chat_sessions",
    "chat_history",
    "user_favorites",
    "user_activity_history",
    "system_settings",
    "schema_migrations",
]


def _default_file_targets() -> Dict[str, Path]:
    """Resolves all persistent runtime directories included in a full backup."""
    return {
        "books": settings.BOOKS_INFO_DIR,
        "chroma_db": settings.CHROMA_PATH,
        "user_ids": settings.BASE_DIR / "data" / "user_ids",
        "profile_uploads": settings.BASE_DIR / "static" / "uploads",
    }


def _default_telemetry_db_path() -> Path:
    env_db = os.environ.get("LIBRE_TELEMETRY_DB", "").strip()
    if env_db:
        return Path(env_db)
    return settings.BASE_DIR / "libre_library.db"


def _sqlite_online_backup(src_db: Path, dst_db: Path) -> bool:
    """Performs a WAL-safe online SQLite backup using sqlite3.Connection.backup()."""
    if not src_db.exists():
        return False
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src_db), timeout=15.0)
    dst_conn = sqlite3.connect(str(dst_db), timeout=15.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return True


def _restore_sqlite_file(src_db: Path, target_db: Path) -> bool:
    """Safely restores a SQLite backup file and clears stale WAL/SHM sidecars."""
    if not src_db.exists():
        return False
    target_db.parent.mkdir(parents=True, exist_ok=True)
    for sidecar in (Path(f"{target_db}-wal"), Path(f"{target_db}-shm")):
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                pass
    tmp_target = target_db.with_suffix(f".restore_{uuid.uuid4().hex[:6]}.tmp")
    shutil.copy2(src_db, tmp_target)
    tmp_target.replace(target_db)
    return True


async def create_backup(
    db: Any,
    output_root: Path,
    *,
    include_files: bool = True,
    file_targets: Optional[Dict[str, Path]] = None,
    telemetry_db_path: Optional[Path] = None,
) -> Path:
    """Dump MongoDB collections to BSON-extended JSON and archive books, ChromaDB, IDs, uploads, and SQLite telemetry."""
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
        targets = file_targets if file_targets is not None else _default_file_targets()
        for label, src in targets.items():
            if src and src.exists():
                shutil.copytree(src, dest / "files" / label, dirs_exist_ok=True)
                copied_dirs.append(label)

        telem_src = telemetry_db_path if telemetry_db_path is not None else _default_telemetry_db_path()
        if telem_src and _sqlite_online_backup(telem_src, dest / "files" / "telemetry" / telem_src.name):
            copied_dirs.append("telemetry_sqlite")

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "db_name": getattr(db, "name", settings.DB_NAME),
        "collections": counts,
        "files": copied_dirs,
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return dest


async def restore_backup(
    db: Any,
    backup_dir: Path,
    *,
    restore_files: bool = False,
    file_targets: Optional[Dict[str, Path]] = None,
    telemetry_db_path: Optional[Path] = None,
) -> Dict[str, int]:
    """Safely restores collections from ``backup_dir`` into ``db`` using pre-validation and staged swaps."""
    mongo_dir = backup_dir / "mongo"
    if not mongo_dir.exists():
        raise FileNotFoundError(f"Backup mongo directory not found: {mongo_dir}")

    # Phase 1: Parse and validate EVERY JSON file before touching any live collection
    parsed_collections: Dict[str, List[Any]] = {}
    for json_file in sorted(mongo_dir.glob("*.json")):
        coll_name = json_file.stem
        docs = json_util.loads(json_file.read_text(encoding="utf-8"))
        if not isinstance(docs, list):
            raise ValueError(f"Backup file {json_file.name} must contain a JSON array.")
        parsed_collections[coll_name] = docs

    # Phase 2: Stage-and-swap each collection so existing data is never wiped before new docs persist
    restored: Dict[str, int] = {}
    stage_token = uuid.uuid4().hex[:8]
    for coll_name, docs in parsed_collections.items():
        if not docs:
            restored[coll_name] = 0
            continue

        staging_name = f"__restore_stage_{stage_token}_{coll_name}"
        staging_col = db[staging_name]
        if hasattr(staging_col, "rename") and hasattr(staging_col, "drop"):
            try:
                await staging_col.drop()
                await staging_col.insert_many(docs)
                await staging_col.rename(coll_name, dropTarget=True)
            except Exception:
                try:
                    await staging_col.drop()
                except Exception:
                    pass
                raise
        else:
            # Fallback for lightweight mock DBs without rename()
            await db[coll_name].delete_many({})
            await db[coll_name].insert_many(docs)

        restored[coll_name] = len(docs)

    if restore_files:
        files_root = backup_dir / "files"
        targets = file_targets if file_targets is not None else _default_file_targets()
        for label, target in targets.items():
            src = files_root / label
            if src.exists():
                target.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src, target, dirs_exist_ok=True)

        telem_dir = files_root / "telemetry"
        if telem_dir.exists():
            db_files = sorted(telem_dir.glob("*.db"))
            if db_files:
                telem_target = telemetry_db_path if telemetry_db_path is not None else _default_telemetry_db_path()
                _restore_sqlite_file(db_files[0], telem_target)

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
