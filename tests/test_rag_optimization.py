"""TDD tests for RAG pipeline & ChatService optimizations (accuracy, latency, anti-hallucination)."""
import threading
import unittest

from core.ai_engine.rag_pipeline import (
    ResilientRAGPipeline,
    chunk_pages_with_headers,
    tokenize_for_bm25,
)
from core.services.chat_service import ChatService


class TestRAGOptimizations(unittest.TestCase):
    def test_tokenize_for_bm25_strips_stopwords_but_keeps_meaningful_terms(self):
        tokens = tokenize_for_bm25("What is symmetric vs asymmetric cryptography in the book?")
        self.assertIn("symmetric", tokens)
        self.assertIn("asymmetric", tokens)
        self.assertIn("cryptography", tokens)
        self.assertNotIn("what", tokens)
        self.assertNotIn("is", tokens)
        self.assertNotIn("in", tokens)
        self.assertNotIn("the", tokens)
        # All-stopword fallback still returns tokens instead of empty
        self.assertTrue(len(tokenize_for_bm25("to be or not to be")) > 0)

    def test_chunk_pages_with_headers_avoids_mid_word_splits(self):
        long_text = " ".join([f"CryptographySentence{i} explains encryption clearly." for i in range(40)])
        chunks = chunk_pages_with_headers(
            [{"page_number": 1, "text": long_text, "source": "digital"}],
            book_title="Crypto 101",
            author="Author",
            chunk_size=220,
            chunk_overlap=40,
        )
        self.assertGreater(len(chunks), 2)
        for ch in chunks[:-1]:
            body = ch["text"].split("\n", 1)[1]
            # Chunk body should end cleanly at sentence punctuation or a complete word, never mid-word
            self.assertTrue(
                body.endswith(".") or body.endswith("clearly") or not body[-1].isalnum() or body.split()[-1].startswith("CryptographySentence") or body.split()[-1] in ("explains", "encryption", "clearly."),
                f"Unexpected mid-word truncation at end of chunk: ...{body[-30:]!r}",
            )

    def test_filter_results_preserves_chunk_id_for_rrf_deduplication(self):
        raw = {
            "ids": [["book1_chunk_7"]],
            "documents": [["Symmetric encryption uses the same key."]],
            "metadatas": [[{"book_id": "book1", "title": "Crypto", "page": 3, "source": "digital"}]],
            "distances": [[0.22]],
        }
        vec_hits = ResilientRAGPipeline._filter_results(raw, max_distance=0.65)
        self.assertEqual(len(vec_hits), 1)
        self.assertEqual(vec_hits[0].get("id"), "book1_chunk_7")

        bm25_hits = [
            {
                "id": "book1_chunk_7",
                "text": "Symmetric encryption uses the same key.",
                "metadata": {"book_id": "book1", "title": "Crypto", "page": 3, "source": "digital"},
                "bm25_score": 6.5,
                "distance": 0.5,
            }
        ]
        fused = ResilientRAGPipeline._reciprocal_rank_fusion(vec_hits, bm25_hits)
        # Identical chunk from vector + BM25 MUST merge into 1 entry with boosted RRF score
        self.assertEqual(len(fused), 1)
        self.assertEqual(fused[0]["id"], "book1_chunk_7")
        self.assertGreater(fused[0]["rrf_score"], 1.0 / 61.0)

    def test_scoped_bm25_matches_book_id_even_when_source_is_digital(self):
        pipe = ResilientRAGPipeline.__new__(ResilientRAGPipeline)
        pipe._bm25_lock = threading.RLock()
        pipe.enable_hybrid_bm25 = True
        docs = [
            {
                "id": "phm_1",
                "text": "[Book: Project Hail Mary | Page: 1] Ryland Grace wakes up on the Hail Mary spacecraft.",
                "metadata": {"book_id": "phm-uuid", "title": "Project Hail Mary", "source": "digital", "page": 1},
            },
            {
                "id": "crypto_1",
                "text": "[Book: G6 Cryptography | Page: 1] AES symmetric encryption uses 128-bit blocks.",
                "metadata": {"book_id": "crypto-uuid", "title": "G6 Cryptography", "source": "digital", "page": 1},
            },
            {
                "id": "other_1",
                "text": "Unrelated filler document about cooking pasta.",
                "metadata": {"book_id": "cook-uuid", "title": "Cooking", "source": "digital", "page": 1},
            },
        ]
        from rank_bm25 import BM25Okapi
        pipe._bm25_docs = docs
        pipe._bm25_index = BM25Okapi([tokenize_for_bm25(d["text"]) for d in docs])

        # Previously passing both candidate_book_ids AND candidate_sources=['Project Hail Mary'] returned []!
        hits = pipe._search_bm25(
            "Ryland Grace spacecraft",
            top_k=5,
            candidate_book_ids=["phm-uuid"],
            candidate_sources=["Project Hail Mary"],
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "phm_1")

    def test_conversational_followup_query_rewriting(self):
        svc = ChatService()
        history = [
            {"role": "user", "content": "Tell me about Project Hail Mary by Andy Weir"},
            {"role": "assistant", "content": "Project Hail Mary is a sci-fi novel about Ryland Grace..."},
        ]
        rewritten = svc._contextualize_query("How does it end?", history)
        self.assertIn("Project Hail Mary", rewritten)
        self.assertIn("How does it end?", rewritten)

        # Standalone specific query should NOT be polluted by prior turn
        standalone = svc._contextualize_query("What is the difference between DES and AES cryptography?", history)
        self.assertEqual(standalone, "What is the difference between DES and AES cryptography?")

    def test_extract_requested_pages_and_catalog_discovery_routing(self):
        svc = ChatService()
        self.assertEqual(svc.extract_requested_pages("What is explained on page 42?"), [42])
        self.assertEqual(svc.extract_requested_pages("Summarize pages 10-12 please"), [10, 11, 12])
        self.assertEqual(svc.extract_requested_pages("Tell me about cryptography"), [])

        self.assertTrue(svc._is_catalog_discovery_query("What sci-fi novels do we have about space?"))
        self.assertTrue(svc._is_catalog_discovery_query("Recommend a book about Python programming"))
        self.assertFalse(svc._is_catalog_discovery_query("What is AES encryption?"))

    def test_verify_citations_strips_hallucinated_pages_and_keeps_verified_ones(self):
        svc = ChatService()
        citations = [{"source": "G6 Cryptography", "page": 3}, {"source": "G6 Cryptography", "page": 7}]
        raw = "DES was developed by IBM [G6 Cryptography, Page 3] and uses 56-bit keys [G6 Cryptography, Page 99]."
        verified = svc.verify_citations_in_response(raw, citations)
        self.assertIn("[G6 Cryptography, Page 3]", verified)
        self.assertNotIn("Page 99", verified)


if __name__ == "__main__":
    unittest.main()
