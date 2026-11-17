"""Remove only temporary book folders created by integration tests."""

import shutil

from core.config import settings


def remove_test_book_folders(book_ids) -> None:
    root = (settings.BASE_DIR / "data" / "books").resolve()
    for book_id in book_ids:
        if not str(book_id).startswith("test_"):
            continue
        folder = (root / str(book_id)).resolve()
        if folder.parent == root and folder.is_dir():
            shutil.rmtree(folder)
