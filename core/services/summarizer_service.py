"""
Summarizer Service for Libre Library.
Extract-first, LLM-second pipeline:
1. Cached structural extraction (PDF/EPUB/DOCX/PPTX/TXT + offline RapidOCR for images).
2. Deterministic TF-IDF + MMR extractive summarizer with page citations (instant, zero-LLM).
3. Grounded citation-preserving LLM polish across every section (optional).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from nicegui import run

from core.database.mongo_manager import mongo_db
from core.services.extractive_summarizer import (
    ExtractiveSummary,
    build_extractive_summary,
    get_cached_summary,
    put_cached_summary,
)
from core.utils.text_extractor import (
    extract_document_structure,
    extract_text_from_file,
    extract_text_from_image_bytes,
)

logger = logging.getLogger("SUMMARIZER_SERVICE")

SUMMARY_MODES = {
    'detailed': 'Exhaustive Study Guide',
    'brief': 'Executive Overview',
    'concepts': 'Key Concepts & Definitions',
    'qa': 'Q&A Active Recall Prep',
}

SUMMARY_MODE_DESCRIPTIONS = {
    'detailed': 'Chapter-by-chapter breakdown with page citations for thorough exam preparation.',
    'brief': 'High-signal executive highlights and core conclusions you can scan in under 2 minutes.',
    'concepts': 'Extracted terminology, definitions, and core principles anchored to source pages.',
    'qa': 'Active recall questions and grounded answers for self-testing.',
}

SUMMARY_LENGTHS = {
    'short': 'Short',
    'standard': 'Standard',
    'deep': 'Deep',
}

MAX_SINGLE_PASS_CHARS = 10000
CHUNK_SAMPLE_SIZE = 1600

_PLAIN_CITE_RE = re.compile(r'(?<!\[)\[p\.?\s*(\d+)\](?!\()')


class SummarizerService:
    """Domain service for extracting, ranking, caching, and polishing document summaries."""

    @staticmethod
    def partition_document_text(raw_text: str) -> str:
        """Legacy 5-slice fallback partitioner retained for backwards compatibility."""
        clean_text = raw_text.strip()
        if len(clean_text) <= MAX_SINGLE_PASS_CHARS:
            return clean_text
        chunk = CHUNK_SAMPLE_SIZE
        total = len(clean_text)
        p1 = clean_text[:chunk]
        p2 = clean_text[total // 4 : total // 4 + chunk]
        p3 = clean_text[total // 2 : total // 2 + chunk]
        p4 = clean_text[3 * total // 4 : 3 * total // 4 + chunk]
        p5 = clean_text[-chunk:]
        return (
            f"=== PART 1: INTRODUCTION & BEGINNING ===\n{p1}\n\n"
            f"=== PART 2: EARLY SECTIONS ===\n{p2}\n\n"
            f"=== PART 3: CORE MIDDLE SECTIONS ===\n{p3}\n\n"
            f"=== PART 4: ADVANCED / LATER TOPICS ===\n{p4}\n\n"
            f"=== PART 5: CONCLUSION & TAKEAWAYS ===\n{p5}"
        )

    @staticmethod
    def linkify_page_citations(markdown_text: str, book_id: Optional[str]) -> str:
        """Converts plain [p. N] citations into clickable Reader links when book_id is available."""
        if not book_id or not markdown_text:
            return markdown_text
        return _PLAIN_CITE_RE.sub(
            lambda m: f"[[p. {m.group(1)}]](/read/{book_id}?page={m.group(1)})",
            markdown_text,
        )

    @staticmethod
    def build_summary_messages(mode: str, title: str, context_text: str, length: str = 'standard') -> List[Dict[str, str]]:
        """Constructs grounded, citation-preserving prompt messages from ranked section extracts."""
        length_hint = {
            'short': 'Keep it concise and punchy (around 250–400 words).',
            'standard': 'Aim for clear, thorough coverage (around 500–800 words).',
            'deep': 'Provide deep, comprehensive study notes (around 900–1300 words).',
        }.get(length, 'Aim for clear, thorough coverage.')

        grounding_rules = (
            "CRITICAL GROUNDING RULES:\n"
            "1. Use ONLY facts present in the verified section extracts below. Do NOT invent outside claims.\n"
            "2. Keep the [p. N] page citation at the end of every bullet or answer so the student can verify it.\n"
            f"3. {length_hint}\n"
        )

        if mode == 'brief':
            structure = (
                "Structure with:\n"
                "### Executive Summary & Core Objective\n"
                "### Key Findings & Main Themes\n"
                "### Practical Takeaways\n"
            )
        elif mode == 'concepts':
            structure = (
                "Structure with:\n"
                "### Foundational Terminology & Definitions\n"
                "### Core Principles & Frameworks\n"
                "### Key Distinctions to Remember\n"
            )
        elif mode == 'qa':
            structure = (
                "Generate high-yield study questions and grounded answers formatted as:\n"
                "**Q[N]: [Clear, testable question]**\n"
                "**Answer:** [Accurate explanation with [p. N] citation]\n"
            )
        else:
            structure = (
                "Structure with:\n"
                "### 1. Overview & Primary Goals\n"
                "### 2. Section-by-Section Breakdown\n"
                "### 3. Key Methods, Evidence & Concepts\n"
                "### 4. High-Yield Takeaways\n"
            )

        prompt_text = (
            f"You are an academic librarian editing verified study notes for '{title}'.\n\n"
            f"{grounding_rules}\n"
            f"{structure}\n"
            f"--- VERIFIED EXTRACTS FROM: {title} ---\n{context_text}\n--- END OF EXTRACTS ---"
        )
        return [
            {"role": "system", "content": "You are a precise academic summarizer. Never hallucinate beyond the cited extracts."},
            {"role": "user", "content": prompt_text},
        ]

    @staticmethod
    def build_grounded_polish_messages(
        mode: str,
        title: str,
        extractive: ExtractiveSummary,
        length: str = 'standard',
    ) -> List[Dict[str, str]]:
        """Builds LLM polish messages directly from the ranked extractive outline."""
        return SummarizerService.build_summary_messages(mode, title, extractive.grounded_context, length=length)

    @staticmethod
    async def resolve_document_file(book_id: str, book_doc: Optional[dict] = None) -> Optional[str]:
        if not book_doc and book_id:
            book_doc = await mongo_db.get_book_details(book_id)
        return mongo_db.resolve_document_path(book_id, book_doc)

    @staticmethod
    async def extract_book_content(file_path: str) -> Optional[str]:
        if not file_path or not Path(file_path).exists():
            return None
        return await run.io_bound(extract_text_from_file, file_path)

    @staticmethod
    async def extract_structured_content(
        file_path: str,
        *,
        max_ocr_pages: int = 30,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Extracts cached page/chapter structure asynchronously with expanded OCR budget."""
        if not file_path or not Path(file_path).exists():
            return []
        return (
            await run.io_bound(
                lambda: extract_document_structure(
                    file_path,
                    enable_ocr=True,
                    max_ocr_pages=max_ocr_pages,
                    progress_callback=progress_callback,
                )
            )
        ) or []

    @staticmethod
    async def extract_from_uploaded_images(
        files: List[Tuple[str, bytes]],
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Runs offline RapidOCR across one or more uploaded images (handouts, slides, notes)."""
        def _run() -> List[Dict[str, Any]]:
            pages: List[Dict[str, Any]] = []
            total = len(files)
            for idx, (filename, raw_bytes) in enumerate(files, start=1):
                if progress_callback:
                    progress_callback(idx, total, f"Reading image {idx}/{total} ({filename})...")
                txt = extract_text_from_image_bytes(raw_bytes)
                if txt:
                    pages.append({
                        'page': idx,
                        'page_number': idx,
                        'type': 'image',
                        'text': f"{filename}\n{txt}",
                        'source': 'ocr',
                    })
            return pages
        return (await run.io_bound(_run)) or []

    @staticmethod
    async def generate_quick_summary(
        pages: List[Dict[str, Any]],
        *,
        title: str,
        book_id: Optional[str] = None,
        mode: str = 'detailed',
        length: str = 'standard',
        page_start: Optional[int] = None,
        page_end: Optional[int] = None,
        cache_token: Optional[Tuple[Any, ...]] = None,
    ) -> ExtractiveSummary:
        """Runs (or retrieves cached) deterministic extractive summary in milliseconds."""
        cache_key = None
        if cache_token is not None:
            cache_key = (cache_token, mode, length, page_start, page_end, 'quick')
            hit = get_cached_summary(cache_key)
            if hit is not None:
                return hit

        result = await run.io_bound(
            lambda: build_extractive_summary(
                pages,
                title=title,
                book_id=book_id,
                mode=mode,
                length=length,
                page_start=page_start,
                page_end=page_end,
            )
        )
        if result is None:
            result = build_extractive_summary(
                pages,
                title=title,
                book_id=book_id,
                mode=mode,
                length=length,
                page_start=page_start,
                page_end=page_end,
            )
        if cache_key is not None and result.markdown:
            put_cached_summary(cache_key, result)
        return result

    @staticmethod
    async def save_summary_to_database(book_id: str, summary_text: str) -> bool:
        return await mongo_db.save_book_summary(book_id, summary_text)


summarizer_service = SummarizerService()
