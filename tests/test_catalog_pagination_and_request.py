"""Tests for catalog search-to-request handoff (no AttributeError) and MongoDB server-side pagination."""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from core.database.repositories.book_repository import BookRepository


class TestCatalogPaginationAndRequestHandoff(unittest.IsolatedAsyncioTestCase):
    async def test_no_results_renders_request_button_without_attribute_error(self):
        from nicegui import Client, ui
        from ui.pages.book_collection import BookCollection

        fake_storage_user = {"role": "student", "user_id": "u-1"}
        fake_app = MagicMock()
        fake_app.storage.user = fake_storage_user
        fake_app.storage.client = {}

        fake_mongo = MagicMock()
        fake_mongo.get_books_page = AsyncMock(return_value={"items": [], "total": 0, "page": 1, "page_size": 28})

        page = BookCollection(initial_q="Compiler Design 9th Ed")
        page.total_catalog_books = 2500

        with Client(ui.page("/books")), \
             patch("ui.pages.book_collection.app", fake_app), \
             patch("ui.pages.book_collection.mongo_db", fake_mongo), \
             patch("ui.pages.book_collection.get_current_user_role", return_value="student"), \
             patch("ui.pages.book_collection.ui.run_javascript"), \
             patch("ui.pages.book_collection.ui.navigate") as fake_nav:
            page.grid_container = ui.element("div")
            page.load_more_btn = ui.button("Load More Books")
            # Must not raise AttributeError: 'BookCollection' object has no attribute 'search_query'
            await page.fetch_catalog_page(reset=True)

            self.assertEqual(page.search_query, "Compiler Design 9th Ed")
            self.assertEqual(page.total_matches, 0)

            # Find the rendered Request-a-Book button and invoke its click handler
            req_btns = [
                el for el in page.grid_container.descendants()
                if el._props.get("data-testid") == "catalog-request-missing-btn"
            ]
            self.assertEqual(len(req_btns), 1)
            self.assertIn('Request "Compiler Design 9th Ed"', str(req_btns[0].text))
            # Trigger on_click listener
            for listener in req_btns[0]._event_listeners.values():
                if listener.type == "click":
                    listener.handler(None)
            self.assertEqual(fake_storage_user.get("request_book_title"), "Compiler Design 9th Ed")
            fake_nav.to.assert_called_with("/requisitions")

    async def test_book_repository_get_books_page_combines_filters_with_and_and_paginates(self):
        repo = BookRepository()
        captured_filters = []

        class FakeCursor:
            def __init__(self, items):
                self._items = items
                self._skip = 0
                self._limit = 24

            def sort(self, spec):
                return self

            def skip(self, n):
                self._skip = n
                return self

            def limit(self, n):
                self._limit = n
                return self

            async def to_list(self, length=None):
                return self._items[self._skip : self._skip + self._limit]

        class FakeBooksCol:
            def __init__(self, items):
                self._items = items

            async def count_documents(self, flt):
                captured_filters.append(flt)
                if "$text" in str(flt):
                    return 0  # Force regex fallback
                return len(self._items)

            def find(self, flt, proj=None):
                return FakeCursor(self._items)

        all_items = [{"id": f"b-{i}", "title": f"Older Book {i}"} for i in range(60)]
        repo.set_db({"books": FakeBooksCol(all_items)})

        res = await repo.get_books_page(
            page=2,
            page_size=28,
            sort_by="Oldest",
            format_filter="PDF",
            shelf_filter="CS Core",
            author_filter="Knuth",
            campus_filter="Tandag",
            book_ids=["b-28", "b-29"],
            search_query="Older Book",
        )
        self.assertEqual(res["total"], 60)
        self.assertEqual(res["page"], 2)
        self.assertEqual(len(res["items"]), 28)
        self.assertEqual(res["items"][0]["id"], "b-28")

        # Verify all filters were combined via $and without clobbering $or clauses
        final_flt = captured_filters[-1]
        self.assertIn("$and", final_flt)
        self.assertGreaterEqual(len(final_flt["$and"]), 6)

        # Explicit empty book_ids (e.g. Favorites tab with 0 favorites) returns 0 immediately
        empty_res = await repo.get_books_page(page=1, page_size=28, book_ids=[])
        self.assertEqual(empty_res["items"], [])
        self.assertEqual(empty_res["total"], 0)


if __name__ == "__main__":
    unittest.main()
