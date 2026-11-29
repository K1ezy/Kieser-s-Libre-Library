"""Offline Golden 20-Query RAG Evaluation Harness for Libre-Library.

Measures Hit@3, MRR (Mean Reciprocal Rank), and p50/p95 retrieval latency across
novels, CS textbooks, course handouts, and cross-catalog discovery queries.

Usage:
    python tools/eval_rag.py
"""
from __future__ import annotations

import asyncio
import statistics
import time
from typing import List, Tuple

from core.ai_engine.rag_pipeline import tars_archive
from core.database.mongo_manager import mongo_db
from core.services.chat_service import ChatService

# (query, expected_title_substring_lowercase)
GOLDEN_QUERIES: List[Tuple[str, str]] = [
    ("What is symmetric vs asymmetric cryptography?", "cryptography"),
    ("Who is Ryland Grace in Project Hail Mary?", "project hail mary"),
    ("What happens to Winston Smith in 1984?", "1984"),
    ("What is Retrieval Augmented Generation?", "retrieval augmented generation"),
    ("Explain software testing levels", "software testing"),
    ("Who is Sherlock Holmes's companion?", "sherlock"),
    ("Tell me about Jay Gatsby and Daisy Buchanan", "great gatsby"),
    ("What is the plot of Pride and Prejudice?", "pride and prejudice"),
    ("Who is Captain Ahab chasing?", "moby"),
    ("Explain Atticus Finch in To Kill a Mockingbird", "mockingbird"),
    ("What is Dune about on Arrakis?", "dune"),
    ("Tell me about Five Feet Apart", "five feet apart"),
    ("What is Lights Out by Navessa Allen about?", "lights out"),
    ("What is Blockchain For Dummies about?", "blockchain"),
    ("What is C++ Today about?", "c++"),
    ("What is representation learning for natural language processing?", "representation learning"),
    ("What sci-fi novels do we have about space survival?", "project hail mary"),
    ("Recommend a book about fantasy adventures in Narnia", "narnia"),
    ("Which books by J. R. R. Tolkien are in the catalog?", "tolkien"),
    ("What books do we have about Python programming?", "python"),
]


async def run_eval() -> None:
    await mongo_db.initialize()
    tars_archive.ensure_initialized()
    svc = ChatService()

    # Warm up embedder + reranker
    _ = tars_archive.search_with_metadata("warmup", top_k=2)

    hits_at_3 = 0
    rr_sum = 0.0
    latencies_ms: List[float] = []

    print(f"Running Golden RAG Eval ({len(GOLDEN_QUERIES)} queries)...\n")
    for idx, (query, expected) in enumerate(GOLDEN_QUERIES, start=1):
        t0 = time.perf_counter()
        _rag_text, citations = await svc.perform_rag_search(query, top_k=4)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(dt_ms)

        titles = [
            str(c.get("source") or c.get("title") or "").lower()
            for c in citations
        ]
        rank = None
        for r_idx, t in enumerate(titles[:3], start=1):
            if expected in t:
                rank = r_idx
                break

        if rank is not None:
            hits_at_3 += 1
            rr_sum += 1.0 / rank
            status = f"HIT@{rank}"
        else:
            status = "MISS "

        top_preview = titles[:2] if titles else ["<none>"]
        print(f"[{idx:02d}] {status} ({dt_ms:6.1f}ms) | {query[:46]:<46} -> {top_preview}")

    total = len(GOLDEN_QUERIES)
    hit_rate = (hits_at_3 / total) * 100.0
    mrr = rr_sum / total
    p50 = statistics.median(latencies_ms)
    p95 = sorted(latencies_ms)[min(total - 1, int(total * 0.95))]

    print("\n" + "=" * 72)
    print(f"Hit@3 : {hits_at_3}/{total} ({hit_rate:.1f}%)")
    print(f"MRR   : {mrr:.3f}")
    print(f"p50   : {p50:.1f} ms  |  p95: {p95:.1f} ms")
    print("=" * 72)


if __name__ == "__main__":
    asyncio.run(run_eval())
