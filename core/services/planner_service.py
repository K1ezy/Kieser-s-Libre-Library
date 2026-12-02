import asyncio
import logging
import os
import tempfile
import time
from pathlib import Path
from threading import Event
from typing import Any, Callable, Optional

from core.database.mongo_manager import mongo_db
from core.services.flashcard_extraction import extract_cards
from core.services.quiz_generation import (
    DEFAULT_QUIZ_QUESTIONS,
    build_quiz_questions,
    validate_quiz_count,
)
from core.utils.text_extractor import extract_document_structure


logger = logging.getLogger(__name__)


def _unit_label(kind: str) -> str:
    return {'page': 'pages', 'slide': 'slides'}.get(kind, 'sections')


class FlashcardService:
    """Build and save offline study decks and practice quizzes from library documents or uploads."""

    async def get_deck(self, task_id: str) -> Optional[dict[str, Any]]:
        """Retrieves deck (including optional quiz) from MongoDB."""
        return await mongo_db.get_deck(task_id)

    async def get_decks_for_tasks(self, task_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Retrieves deck/quiz records for multiple tasks."""
        return await mongo_db.get_decks_for_tasks(task_ids)

    async def record_quiz_score(self, task_id: str, correct: int, total: int) -> bool:
        """Persists the latest completed quiz score for a topic."""
        return await mongo_db.record_quiz_score(task_id, correct, total)

    async def delete_deck(self, task_id: str) -> bool:
        """Deletes deck and quiz from MongoDB."""
        await mongo_db.delete_deck(task_id)
        return True

    async def delete_deck_by_task(self, task_id: str) -> bool:
        """Alias for delete_deck."""
        return await self.delete_deck(task_id)

    async def _resolve_source_path(self, file_obj: Any) -> tuple[Optional[Path], str, Optional[str], Optional[str]]:
        """Resolve a library ID, path, bytes, staged upload dict, or NiceGUI upload to a readable path.

        Returns (direct_path, filename, temp_path, error_message).
        """
        filename = "document.txt"
        direct_path: Optional[Path] = None
        temp_path: Optional[str] = None

        # Case A: String or Path (direct file path or library book ID)
        if isinstance(file_obj, (str, Path)):
            cand_path = Path(str(file_obj))
            if cand_path.exists() and cand_path.is_file():
                direct_path = cand_path
                filename = cand_path.name
            else:
                book_id = str(file_obj).strip()
                book_doc = await mongo_db.get_book_details(book_id)
                resolved = mongo_db.books.resolve_document_path(book_id, book_doc)
                if resolved and Path(resolved).exists():
                    direct_path = Path(resolved)
                    filename = direct_path.name
                elif book_doc:
                    filename = book_doc.get('title', 'Library Document') + '.pdf'

        # Case B: Staged upload dict {'filename': str, 'content': bytes}
        elif isinstance(file_obj, dict) and 'content' in file_obj:
            filename = str(file_obj.get('filename') or 'document.txt')
            content_bytes = file_obj.get('content')
            if not content_bytes:
                return None, filename, None, "Could not read data from the selected document or upload."
            _, ext = os.path.splitext(filename)
            ext = ext.lower() or '.txt'
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(content_bytes)
                temp_path = tmp.name
            direct_path = Path(temp_path)

        # Case C: Upload object from NiceGUI or raw bytes
        if not direct_path:
            content_bytes = None
            upload_file: Any = getattr(file_obj, 'file', file_obj)
            if hasattr(upload_file, 'name'):
                filename = upload_file.name

            save_fn: Any = getattr(upload_file, 'save', None)
            if save_fn is not None:
                _, ext = os.path.splitext(filename)
                ext = ext.lower() or '.pdf'
                tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
                tmp.close()
                temp_path = tmp.name
                await save_fn(temp_path)
                direct_path = Path(temp_path)
            else:
                if hasattr(upload_file, 'read'):
                    res = upload_file.read()
                    content_bytes = await res if asyncio.iscoroutine(res) else res
                elif hasattr(upload_file, 'content'):
                    c = upload_file.content
                    if isinstance(c, bytes):
                        content_bytes = c
                    elif hasattr(c, 'read'):
                        res = c.read()
                        content_bytes = await res if asyncio.iscoroutine(res) else res
                elif isinstance(file_obj, bytes):
                    content_bytes = file_obj

                if not content_bytes:
                    return None, filename, temp_path, "Could not read data from the selected document or upload."

                _, ext = os.path.splitext(filename)
                ext = ext.lower() or '.txt'
                with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                    tmp.write(content_bytes)
                    temp_path = tmp.name
                direct_path = Path(temp_path)

        if not direct_path or not direct_path.exists():
            return None, filename, temp_path, "Physical file could not be accessed."

        return direct_path, filename, temp_path, None

    async def _extract_in_worker(
        self,
        direct_path: Path,
        cancelled: Event,
        selector: Callable[[list[dict[str, Any]], Event], list[dict[str, Any]]],
    ) -> tuple[bool, list[dict[str, Any]], dict[str, Any]]:
        """Run document extraction and item selection once in a background thread."""
        def read_and_select() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            sections = extract_document_structure(str(direct_path), cancel_event=cancelled)
            items = selector(sections, cancelled)
            coverage: dict[str, Any] = {'readable_units': len(sections)}
            if sections and 'total_pages' in sections[0]:
                coverage['total_pages'] = sections[0]['total_pages']
            return items, coverage

        worker = asyncio.create_task(asyncio.to_thread(read_and_select))
        try:
            items, coverage = await asyncio.shield(worker)
            return True, items, coverage
        except asyncio.CancelledError:
            cancelled.set()
            await worker
            return False, [], {}

    async def generate_deck(
        self,
        task_id: str,
        file_obj: Any,
        on_status=None,
        cancel_event: Optional[Event] = None,
        quantity: int = 15,
        source_book_id: Optional[str] = None,
    ) -> tuple[bool, str]:
        """Extract study cards across the document and save a deck for the task."""
        temp_path = None
        start_time = time.perf_counter()
        cancelled = cancel_event if cancel_event is not None else Event()
        target_quantity = min(30, max(1, int(quantity or 15)))

        if cancelled.is_set():
            return False, "Generation cancelled by user."

        try:
            if on_status:
                on_status("Locating document...")

            direct_path, filename, temp_path, error = await self._resolve_source_path(file_obj)
            if cancelled.is_set():
                return False, "Generation cancelled by user."
            if error or not direct_path:
                return False, error or "Physical file could not be accessed."

            if on_status:
                on_status("Reading the document and finding study material...")

            completed, cards, coverage = await self._extract_in_worker(
                direct_path,
                cancelled,
                lambda sections, ev: extract_cards(sections, target_quantity, ev),
            )
            if not completed or cancelled.is_set():
                return False, "Generation cancelled by user."
            if not coverage.get('readable_units'):
                return False, "No readable text was found. Try a copy with selectable text or a clearer scan."
            if not cards:
                return False, "No usable definitions or factual sentences were found. Try a document with more complete text."

            if on_status:
                on_status(f"Saving your study deck ({len(cards)} cards)...")
            if cancelled.is_set():
                return False, "Generation cancelled by user."
            save_kwargs: dict[str, Any] = {'coverage': coverage}
            if source_book_id:
                save_kwargs['source_book_id'] = source_book_id
            if not await mongo_db.save_deck(task_id, filename, cards, **save_kwargs):
                return False, "The flashcards were generated, but the deck could not be saved."

            elapsed = time.perf_counter() - start_time
            return True, f"{len(cards)} flashcards created in {elapsed:.1f}s."

        except asyncio.CancelledError:
            return False, "Generation cancelled by user."
        except Exception:
            logger.exception("Could not generate flashcards for task %s", task_id)
            return False, "Could not generate flashcards from this document."
        finally:
            if temp_path:
                try:
                    Path(temp_path).unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove temporary flashcard source", exc_info=True)

    async def generate_quiz(
        self,
        task_id: str,
        file_obj: Any,
        on_status=None,
        cancel_event: Optional[Event] = None,
        quantity: Any = DEFAULT_QUIZ_QUESTIONS,
        source_book_id: Optional[str] = None,
    ) -> tuple[bool, str]:
        """Extract source-backed multiple-choice questions and save a quiz for the task."""
        temp_path = None
        start_time = time.perf_counter()
        cancelled = cancel_event if cancel_event is not None else Event()

        try:
            target_quantity = validate_quiz_count(quantity)
        except ValueError as err:
            return False, str(err)

        if cancelled.is_set():
            return False, "Generation cancelled by user."

        try:
            if on_status:
                on_status("Locating document...")

            direct_path, filename, temp_path, error = await self._resolve_source_path(file_obj)
            if cancelled.is_set():
                return False, "Generation cancelled by user."
            if error or not direct_path:
                return False, error or "Physical file could not be accessed."

            if on_status:
                on_status("Reading the document and building practice questions...")

            completed, questions, coverage = await self._extract_in_worker(
                direct_path,
                cancelled,
                lambda sections, ev: build_quiz_questions(sections, target_quantity, ev),
            )
            if not completed or cancelled.is_set():
                return False, "Generation cancelled by user."
            if not coverage.get('readable_units'):
                return False, "No readable text was found. Try a copy with selectable text or a clearer scan."
            if not questions:
                return (
                    False,
                    "Could not create multiple-choice questions with enough distinct, source-backed choices "
                    "from this document. Choose another source with clearer definitions or concepts.",
                )

            sources = {(q['source']['kind'], q['source']['number']) for q in questions if q.get('source')}
            unit_kind = next(iter(sources))[0] if sources else 'section'
            coverage['represented_units'] = len(sources)
            coverage['unit_kind'] = unit_kind

            if on_status:
                on_status(f"Saving your practice quiz ({len(questions)} questions)...")
            if cancelled.is_set():
                return False, "Generation cancelled by user."
            quiz_save_kwargs: dict[str, Any] = {
                'requested_count': target_quantity,
                'coverage': coverage,
            }
            if source_book_id:
                quiz_save_kwargs['source_book_id'] = source_book_id
            if not await mongo_db.save_quiz(task_id, filename, questions, **quiz_save_kwargs):
                return False, "The practice quiz was generated, but it could not be saved."

            elapsed = time.perf_counter() - start_time
            if len(questions) < target_quantity:
                unit_name = _unit_label(unit_kind)
                readable = coverage['readable_units']
                return (
                    True,
                    f"Generated {len(questions)} of {target_quantity} requested questions "
                    f"from {len(sources)} of {readable} readable {unit_name}.",
                )
            return True, f"{len(questions)} practice quiz questions created in {elapsed:.1f}s."

        except asyncio.CancelledError:
            return False, "Generation cancelled by user."
        except Exception:
            logger.exception("Could not generate practice quiz for task %s", task_id)
            return False, "Could not generate a practice quiz from this document."
        finally:
            if temp_path:
                try:
                    Path(temp_path).unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove temporary quiz source", exc_info=True)


planner_service = FlashcardService()
