import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import Request
from fastapi.responses import FileResponse

from main import protected_book_file


def request_with_headers(headers=None):
    return Request({
        "type": "http", "method": "GET", "path": "/static_books/book-1/file.pdf",
        "headers": headers or [], "query_string": b"", "scheme": "http",
        "server": ("localhost", 8080), "client": ("127.0.0.1", 1),
    })


class TestBookAssetAccess(unittest.IsolatedAsyncioTestCase):
    async def test_anonymous_book_request_is_rejected(self):
        with patch("main.session_user_id", new_callable=AsyncMock, return_value=None):
            response = await protected_book_file("book-1", "file.pdf", request_with_headers())
        self.assertEqual(response.status_code, 401)

    async def test_signed_in_reader_can_open_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "book-1" / "file.pdf"
            file.parent.mkdir()
            file.write_bytes(b"%PDF-1.4")
            with patch("main.ORGANIZED_BOOKS_DIR", Path(tmp)), \
                 patch("main.session_user_id", new_callable=AsyncMock, return_value="u1"):
                response = await protected_book_file("book-1", "file.pdf", request_with_headers())
            self.assertIsInstance(response, FileResponse)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "private, no-store")

    async def test_opds_reader_can_open_file_with_valid_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "book-1" / "file.pdf"
            file.parent.mkdir()
            file.write_bytes(b"%PDF-1.4")
            request = request_with_headers([(b"authorization", b"Basic credential")])
            with patch("main.ORGANIZED_BOOKS_DIR", Path(tmp)), \
                 patch("main.session_user_id", new_callable=AsyncMock, return_value=None), \
                 patch("main.check_opds_auth", new_callable=AsyncMock, return_value=True) as auth:
                response = await protected_book_file("book-1", "file.pdf", request)
            self.assertEqual(response.status_code, 200)
            auth.assert_awaited_once_with(request, allow_initial_setup=False)

    async def test_path_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("main.ORGANIZED_BOOKS_DIR", Path(tmp)), \
                 patch("main.session_user_id", new_callable=AsyncMock, return_value="u1"):
                response = await protected_book_file("book-1", "../secret.txt", request_with_headers())
            self.assertEqual(response.status_code, 404)
