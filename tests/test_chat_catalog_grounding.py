"""Regression tests for catalog-grounded TARS chat retrieval (anti-hallucination)."""
import unittest
from unittest.mock import AsyncMock, patch

from core.services.chat_service import ChatService


class TestChatCatalogGrounding(unittest.IsolatedAsyncioTestCase):
    async def test_query_naming_catalog_book_injects_verified_record_and_scopes_rag(self):
        svc = ChatService()
        phm = {
            "_id": "mongo-phm",
            "id": "67594f3a-99c5-416d-89e4-575e7a32924d",
            "title": "Project Hail Mary",
            "display_author": "Andy Weir;",
            "file_type": "epub",
            "total_pages": 599,
            "description": "Ryland Grace is the sole survivor on a desperate, last-chance mission to save Earth.",
        }

        with patch.object(svc, "_match_catalog_book_in_query", new=AsyncMock(return_value=phm)):
            with patch("core.services.chat_service.tars_archive.search_with_metadata", return_value=[]) as mock_search:
                with patch("core.services.chat_service.tars_archive.get_book_intro_chunks", return_value=[]):
                    rag_text, citations = await svc.perform_rag_search(
                        "If the book/novel project hail mary exist in the catalog, what type of file is it. pdf or epub and then what is the complete synopsis of it?"
                    )

        self.assertIn("Exists in Catalog: Yes", rag_text)
        self.assertIn("Title: Project Hail Mary", rag_text)
        self.assertIn("File Format: EPUB", rag_text)
        self.assertIn("Ryland Grace is the sole survivor", rag_text)
        self.assertNotIn("G6 Cryptography", rag_text)
        self.assertEqual(len(citations), 1)
        self.assertEqual(citations[0]["source"], "Project Hail Mary")
        self.assertEqual(citations[0]["page"], "Catalog Record")

        # Verify vector search was strictly scoped to the matched book (never global fallback)
        mock_search.assert_called_once()
        kwargs = mock_search.call_args.kwargs
        self.assertFalse(kwargs["fallback_to_library"])
        self.assertIn("67594f3a-99c5-416d-89e4-575e7a32924d", kwargs["candidate_book_ids"])

    def test_system_persona_forbids_dumping_unrelated_documents(self):
        svc = ChatService()
        persona = svc.build_system_persona()
        self.assertIn("ZERO OFF-TOPIC DUMPING", persona)
        self.assertIn("NEVER summarize, quote, or cite unrelated documents", persona)


if __name__ == "__main__":
    unittest.main()
