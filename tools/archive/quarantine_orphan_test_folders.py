"""Move unreferenced test or cover-only book folders to a reversible backup."""

import argparse
import json
import shutil
from datetime import datetime, timezone

from pymongo import MongoClient

from core.config import settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--include-cover-only", action="store_true")
    args = parser.parse_args()

    workspace = settings.BASE_DIR.resolve()
    root = (workspace / "data" / "books").resolve()
    backup_root = (workspace / "backups").resolve()
    assert root.is_relative_to(workspace) and backup_root.is_relative_to(workspace)

    client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=3000)
    try:
        book_ids = {
            str(book["id"]) for book in client[settings.DB_NAME].books.find({}, {"id": 1})
            if book.get("id")
        }
    finally:
        client.close()

    candidates = []
    for folder in root.iterdir():
        if not folder.is_dir() or folder.name in book_ids:
            continue
        files = list(folder.iterdir())
        cover_only = bool(files) and all(
            path.is_file() and path.name.lower() in {"cover.jpg", "cover.png", "cover.webp"}
            for path in files
        )
        if folder.name.startswith("test_") or (args.include_cover_only and cover_only):
            candidates.append(folder)
    print(f"Unreferenced folders eligible for quarantine: {len(candidates)}")
    if not args.apply or not candidates:
        return

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = (backup_root / f"orphan_book_folders_{stamp}").resolve()
    assert destination.parent == backup_root and destination.is_relative_to(workspace)
    destination.mkdir(parents=True, exist_ok=False)
    moved = []
    for folder in candidates:
        source = folder.resolve()
        target = (destination / folder.name).resolve()
        assert source.parent == root and source.is_relative_to(workspace)
        assert target.parent == destination and target.is_relative_to(workspace)
        shutil.move(str(source), str(target))
        moved.append(folder.name)
    (destination / "manifest.json").write_text(json.dumps(moved, indent=2), encoding="utf-8")
    print(f"Moved {len(moved)} folders to {destination}")


if __name__ == "__main__":
    main()
