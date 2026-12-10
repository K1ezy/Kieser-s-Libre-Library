import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import FastAPI
import httpx

from core.database.repositories.progress_repository import ProgressRepository
from core.external_api.progress_router import progress_router
from core.auth.jwt_handler import require_api_user_id

SESSION_USER = "session_user"
from ui.pages.reader_interface import BookReader


class TestReadingProgressRepository(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.repo = ProgressRepository(self.mock_db)

    async def test_save_reading_progress_with_cfi(self):
        self.mock_db['reading_progress'].find_one = AsyncMock(return_value=None)
        self.mock_db['reading_progress'].update_one = AsyncMock(return_value=MagicMock(acknowledged=True))

        res = await self.repo.save_reading_progress(
            user_id="user_123",
            book_id="book_abc",
            current_page=25,
            total_pages=100,
            status="reading",
            cfi="epubcfi(/6/14[ch2]!/4/2:0)",
            client_timestamp=1790000000.0
        )
        self.assertTrue(res)
        self.mock_db['reading_progress'].update_one.assert_called_once()
        args = self.mock_db['reading_progress'].update_one.call_args[0]
        query, update = args[0], args[1]
        self.assertEqual(query, {"user_id": "user_123", "book_id": "book_abc"})
        self.assertEqual(update["$set"]["current_page"], 25)
        self.assertEqual(update["$set"]["progress_percent"], 25.0)
        self.assertEqual(update["$set"]["cfi"], "epubcfi(/6/14[ch2]!/4/2:0)")

    async def test_save_reading_progress_preserves_existing_cfi(self):
        existing_doc = {
            "user_id": "user_123",
            "book_id": "book_abc",
            "current_page": 20,
            "cfi": "epubcfi(/6/12!/4:0)",
            "last_read_at": 1790000000.0
        }
        self.mock_db['reading_progress'].find_one = AsyncMock(return_value=existing_doc)
        self.mock_db['reading_progress'].update_one = AsyncMock(return_value=MagicMock(acknowledged=True))

        # Save without providing cfi
        res = await self.repo.save_reading_progress(
            user_id="user_123",
            book_id="book_abc",
            current_page=21,
            total_pages=100,
            status="reading",
            cfi=None,
            client_timestamp=1790000010.0
        )
        self.assertTrue(res)
        update = self.mock_db['reading_progress'].update_one.call_args[0][1]
        self.assertEqual(update["$set"]["cfi"], "epubcfi(/6/12!/4:0)")

    async def test_save_reading_progress_discards_stale_update(self):
        existing_doc = {
            "user_id": "user_123",
            "book_id": "book_abc",
            "current_page": 50,
            "last_read_at": 1790000100.0
        }
        self.mock_db['reading_progress'].find_one = AsyncMock(return_value=existing_doc)
        self.mock_db['reading_progress'].update_one = AsyncMock()

        # Attempt to save older position (timestamp = 1790000050.0 < 1790000100.0)
        res = await self.repo.save_reading_progress(
            user_id="user_123",
            book_id="book_abc",
            current_page=45,
            total_pages=100,
            client_timestamp=1790000050.0
        )
        self.assertTrue(res)
        self.mock_db['reading_progress'].update_one.assert_not_called()

    @patch('core.services.user_telemetry.telemetry_engine')
    async def test_stale_progress_still_records_real_view_once(self, mock_telemetry):
        self.mock_db['reading_progress'].find_one = AsyncMock(return_value={
            'last_read_at': 1790000100.0, 'current_page': 50,
        })
        self.mock_db['reading_progress'].update_one = AsyncMock()
        res = await self.repo.save_reading_progress(
            user_id='student', book_id='book-a', current_page=5, total_pages=100,
            client_timestamp=1790000050.0, viewed_pages=[5],
        )
        self.assertTrue(res)
        self.mock_db['reading_progress'].update_one.assert_not_called()
        mock_telemetry.record_viewed_pages.assert_called_once_with('student', 'book-a', 100, [5])

    @patch('core.services.user_telemetry.telemetry_engine')
    async def test_status_and_preference_saves_do_not_emit_views(self, mock_telemetry):
        self.mock_db['reading_progress'].find_one = AsyncMock(return_value=None)
        self.mock_db['reading_progress'].update_one = AsyncMock()
        await self.repo.save_reading_progress(
            user_id='student', book_id='book-a', current_page=100, total_pages=100,
            status='completed', theme='sepia',
        )
        self.assertIsNone(mock_telemetry.record_reading_activity.call_args.kwargs['viewed_pages'])
        mock_telemetry.record_viewed_pages.assert_not_called()


class TestNativeReaderViews(unittest.IsolatedAsyncioTestCase):
    async def test_scroll_records_visible_location_even_when_progress_is_unchanged(self):
        reader = BookReader(book_id='book-a', current_page=5, total_pages=9, user_id='student')
        reader.record_native_view = AsyncMock()
        reader.save_progress = AsyncMock()
        await reader.handle_scroll(SimpleNamespace(vertical_percentage=0.5))
        reader.record_native_view.assert_awaited_once_with(5)
        reader.save_progress.assert_not_awaited()


class TestReadingProgressAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.include_router(progress_router)
        self.app.dependency_overrides[require_api_user_id] = lambda: SESSION_USER
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver"
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_sync_forward_navigation(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        mock_mongo.update_book_reading_status = AsyncMock(return_value=True)

        res = await self.client.post("/api/progress/sync", json={
            "book_id": "book_108",
            "user_id": "user_alpha",
            "current_page": 10,
            "total_pages": 100,
            "cfi": "epubcfi(/6/14[ch2]!/4/2:0)"
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["current_page"], 10)
        self.assertEqual(data["total_pages"], 100)
        self.assertEqual(data["progress_percent"], 10.0)
        self.assertEqual(data["cfi"], "epubcfi(/6/14[ch2]!/4/2:0)")
        mock_mongo.save_reading_progress.assert_called_once()

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_accepts_batched_views_and_ignores_invalid_locations(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        mock_mongo.update_book_reading_status = AsyncMock(return_value=True)
        res = await self.client.post('/api/progress/sync', json={
            'book_id': 'book_108', 'user_id': 'student', 'current_page': 50,
            'total_pages': 100, 'viewed_pages': [1, 50, 50, 101],
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(mock_mongo.save_reading_progress.call_args.kwargs['viewed_pages'], [1, 50])

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_rejects_oversized_view_batch(self, mock_mongo):
        res = await self.client.post('/api/progress/sync', json={
            'book_id': 'book_108', 'user_id': 'student', 'current_page': 1,
            'total_pages': 1000, 'viewed_pages': list(range(1, 130)),
        })
        self.assertEqual(res.status_code, 422)
        mock_mongo.save_reading_progress.assert_not_called()

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_sync_backward_navigation(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        mock_mongo.update_book_reading_status = AsyncMock(return_value=True)

        res = await self.client.post("/api/progress/sync", json={
            "book_id": "book_108",
            "user_id": "user_alpha",
            "current_page": 5,
            "total_pages": 100,
            "cfi": "epubcfi(/6/8[ch1]!/4/1:0)"
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["current_page"], 5)
        self.assertEqual(data["progress_percent"], 5.0)

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_sync_completed_status_transition(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        mock_mongo.update_book_reading_status = AsyncMock(return_value=True)

        res = await self.client.post("/api/progress/sync", json={
            "book_id": "book_108",
            "user_id": "user_alpha",
            "current_page": 100,
            "total_pages": 100
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["reading_status"], "completed")
        self.assertEqual(data["progress_percent"], 100.0)

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_sync_pdf_progress(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        mock_mongo.update_book_reading_status = AsyncMock(return_value=True)

        # PDF with 66 pages at page 10: progress formula ((10-1)/(66-1))*100 = 13.8%
        res = await self.client.post("/api/progress/sync", json={
            "book_id": "pdf_book_11",
            "user_id": "student_1",
            "current_page": 10,
            "total_pages": 66,
            "progress_percent": 13.8,
            "cfi": None
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["current_page"], 10)
        self.assertEqual(data["total_pages"], 66)
        self.assertEqual(data["progress_percent"], 13.8)
        self.assertIsNone(data["cfi"])

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_sync_with_appearance_preferences(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        mock_mongo.update_book_reading_status = AsyncMock(return_value=True)
        mock_mongo.save_reader_preferences = AsyncMock(return_value=True)

        res = await self.client.post("/api/progress/sync", json={
            "book_id": "epub_book_99",
            "user_id": "student_reader",
            "current_page": 40,
            "total_pages": 200,
            "progress_percent": 20.0,
            "theme": "sepia",
            "font_size": 18,
            "font_family": "serif",
            "line_height": 1.65
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["theme"], "sepia")
        self.assertEqual(data["font_size"], 18)
        self.assertEqual(data["font_family"], "serif")
        self.assertEqual(data["line_height"], 1.65)
        mock_mongo.save_reader_preferences.assert_called_once_with(
            SESSION_USER,
            {"theme": "sepia", "font_size": 18, "font_family": "serif", "line_height": 1.65}
        )

    @patch('core.external_api.progress_router.mongo_db')
    async def test_api_preferences_get_and_post(self, mock_mongo):
        mock_mongo.get_reader_preferences = AsyncMock(return_value={
            "theme": "dark", "font_size": 20, "font_family": "dyslexic", "line_height": 1.95
        })
        mock_mongo.save_reader_preferences = AsyncMock(return_value=True)

        # GET preferences
        res_get = await self.client.get("/api/progress/preferences")
        self.assertEqual(res_get.status_code, 200)
        data_get = res_get.json()
        self.assertEqual(data_get["preferences"]["theme"], "dark")
        self.assertEqual(data_get["preferences"]["font_size"], 20)

        # POST preferences
        res_post = await self.client.post("/api/progress/preferences", json={
            "theme": "black",
            "font_size": 22,
            "font_family": "sans",
            "line_height": 1.4
        })
        self.assertEqual(res_post.status_code, 200)
        data_post = res_post.json()
        self.assertEqual(data_post["status"], "ok")
        self.assertEqual(data_post["preferences"]["theme"], "black")
        mock_mongo.save_reader_preferences.assert_called_once()

    @patch('core.external_api.progress_router.mongo_db')
    async def test_sync_uses_session_user_not_client_user_id(self, mock_mongo):
        mock_mongo.save_reading_progress = AsyncMock(return_value=True)
        res = await self.client.post("/api/progress/sync", json={
            "book_id": "book_108", "user_id": "victim", "current_page": 2, "total_pages": 10,
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(mock_mongo.save_reading_progress.call_args.kwargs["user_id"], SESSION_USER)

    @patch('core.external_api.progress_router.mongo_db')
    async def test_anonymous_requests_are_rejected(self, mock_mongo):
        self.app.dependency_overrides.clear()
        for method, url, body in [
            ("post", "/api/progress/sync", {"book_id": "book_108", "current_page": 1, "total_pages": 1}),
            ("get", "/api/progress/book_108", None),
            ("get", "/api/progress/preferences", None),
            ("post", "/api/progress/preferences", {"theme": "dark"}),
        ]:
            res = await getattr(self.client, method)(url, **({"json": body} if body else {}))
            self.assertEqual(res.status_code, 401, url)
        mock_mongo.save_reading_progress.assert_not_called()
        mock_mongo.save_reader_preferences.assert_not_called()


class TestBookReaderComponent(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from core.config import settings as _cfg

        self._tmp_dir = tempfile.TemporaryDirectory()
        books_root = Path(self._tmp_dir.name) / "data" / "books"
        (books_root / "11").mkdir(parents=True, exist_ok=True)
        (books_root / "11" / "alice.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        (books_root / "108").mkdir(parents=True, exist_ok=True)
        (books_root / "108" / "sherlock.epub").write_bytes(b"PK\x03\x04dummy-epub")
        witcher_dir = books_root / "The_Complete_Witcher__The_Last___Andrzej_Sapkowski_(1)_ba93"
        witcher_dir.mkdir(parents=True, exist_ok=True)
        (witcher_dir / "witcher.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        self._base_patch = patch.object(_cfg, "BASE_DIR", Path(self._tmp_dir.name))
        self._base_patch.start()

    def tearDown(self):
        self._base_patch.stop()
        self._tmp_dir.cleanup()

    def test_reader_initialization(self):
        reader = BookReader(
            book_id="108",
            current_page=15,
            total_pages=250,
            user_id="user_test",
            saved_cfi="epubcfi(/6/14!/4:0)",
            theme="sepia",
            font_size=18,
            font_family="serif",
            line_height=1.95
        )
        self.assertEqual(reader.book_id, "108")
        self.assertEqual(reader.current_page, 15)
        self.assertEqual(reader.total_pages, 250)
        self.assertEqual(reader.user_id, "user_test")
        self.assertEqual(reader.saved_cfi, "epubcfi(/6/14!/4:0)")
        self.assertEqual(reader.theme, "sepia")
        self.assertEqual(reader.font_size, 18)
        self.assertEqual(reader.font_family, "serif")
        self.assertEqual(reader.line_height, 1.95)

    def test_reader_theme_palette_helpers(self):
        reader_light = BookReader(book_id="108", theme="light")
        cls, bg = reader_light.get_prose_theme_classes()
        self.assertIn("bg-white", cls)
        self.assertEqual(bg, "#f8fafc")

        reader_sepia = BookReader(book_id="108", theme="sepia")
        cls, bg = reader_sepia.get_prose_theme_classes()
        self.assertIn("bg-[#fbf0d9]", cls)
        self.assertEqual(bg, "#f4ecd8")

        reader_dark = BookReader(book_id="108", theme="dark")
        cls, bg = reader_dark.get_prose_theme_classes()
        self.assertIn("bg-[#1e293b]", cls)
        self.assertEqual(bg, "#0f172a")

        reader_black = BookReader(book_id="108", theme="black")
        cls, bg = reader_black.get_prose_theme_classes()
        self.assertIn("bg-[#09090b]", cls)
        self.assertEqual(bg, "#000000")

    def test_reader_invalid_id_rejection(self):
        reader = BookReader(book_id="../../etc/passwd")
        res = reader.find_content_file()
        self.assertFalse(res)
        self.assertIn("Invalid book identifier format", reader.error_msg)

    def test_reader_detects_pdf_and_epub_formats(self):
        # Book 11 is Alice in Wonderland (PDF)
        pdf_reader = BookReader(book_id="11", current_page=1, total_pages=66)
        found_pdf = pdf_reader.find_content_file()
        self.assertTrue(found_pdf)
        self.assertEqual(pdf_reader.file_type, "pdf")
        self.assertIn(".pdf", pdf_reader.file_name.lower())

        # Book 108 is Sherlock Holmes (EPUB)
        epub_reader = BookReader(book_id="108", current_page=1, total_pages=100)
        found_epub = epub_reader.find_content_file()
        self.assertTrue(found_epub)
        self.assertEqual(epub_reader.file_type, "epub")
        self.assertIn(".epub", epub_reader.file_name.lower())

    def test_reader_finds_witcher_pdf_with_special_characters(self):
        witcher_reader = BookReader(book_id="The_Complete_Witcher__The_Last___Andrzej_Sapkowski_(1)_ba93")
        found = witcher_reader.find_content_file()
        self.assertTrue(found, f"Witcher book should be found, error: {witcher_reader.error_msg}")
        self.assertEqual(witcher_reader.file_type, "pdf")
        self.assertIn(".pdf", witcher_reader.file_name.lower())

    def test_reader_resolves_mongo_objectid_via_book_doc(self):
        # Simulates a citation linking to a MongoDB ObjectId while the disk folder is named with the book's UUID/id
        fake_object_id = "6acf9978b9a3f861f256c6bb"
        book_doc = {
            "_id": fake_object_id,
            "id": "11",
            "title": "Alice in Wonderland",
        }
        reader = BookReader(book_id=fake_object_id, book_doc=book_doc)
        found = reader.find_content_file()
        self.assertTrue(found, f"Reader should resolve book folder via book_doc: {reader.error_msg}")
        self.assertEqual(reader.book_id, "11")
        self.assertEqual(reader.file_type, "pdf")
        self.assertTrue(reader.file_url.startswith("/static_books/11/"))

    def test_reader_resolves_via_formats_or_local_path(self):
        fake_id = "507f1f77bcf86cd799439011"
        book_doc = {
            "title": "Sherlock Holmes",
            "formats": {"epub": "/static_books/108/sherlock.epub"},
        }
        reader = BookReader(book_id=fake_id, book_doc=book_doc)
        found = reader.find_content_file()
        self.assertTrue(found, f"Reader should resolve book folder via formats: {reader.error_msg}")
        self.assertEqual(reader.book_id, "108")
        self.assertEqual(reader.file_type, "epub")
        self.assertTrue(reader.file_url.startswith("/static_books/108/"))


if __name__ == '__main__':
    unittest.main()


