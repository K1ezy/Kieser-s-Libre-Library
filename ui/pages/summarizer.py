"""AI Document Summarizer page — Extract-first instant summaries + optional grounded TARS AI polish + Image OCR."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import List, Optional, Tuple

from nicegui import app, ui

from components.header import header
from components.sidebar import sidebar
from components.summarizer_panel import render_outline_and_terms, render_progress_stepper
from core.ai_engine.llm_engine import tars_engine
from core.database.mongo_manager import mongo_db
from core.services.extractive_summarizer import ExtractiveSummary
from core.services.summarizer_service import (
    SUMMARY_LENGTHS,
    SUMMARY_MODE_DESCRIPTIONS,
    SUMMARY_MODES,
    summarizer_service,
)

logger = logging.getLogger("SUMMARIZER")


class SummarizerTool:
    """UI controller for the Extract-First Document & Image Summarizer."""

    def __init__(self):
        self.books: dict[str, str] = {}
        self.source_type: str = 'book'  # 'book' or 'images'
        self.selected_book_id: Optional[str] = None
        self.selected_mode: str = 'detailed'
        self.selected_length: str = 'standard'
        self.page_start: Optional[int] = None
        self.page_end: Optional[int] = None
        self.uploaded_images: List[Tuple[str, bytes]] = []

        self.last_extractive: Optional[ExtractiveSummary] = None
        self.current_summary_text: str = ''
        self.is_ai_polished: bool = False
        self.stepper_stage: int = 0
        self.stepper_status: str = ''

        # UI refs
        self.book_select = None
        self.mode_select = None
        self.mode_desc_label = None
        self.book_controls_box = None
        self.image_controls_box = None
        self.image_list_box = None
        self.page_start_input = None
        self.page_end_input = None
        self.generate_btn = None
        self.polish_btn = None
        self.copy_btn = None
        self.save_doc_btn = None
        self.view_book_btn = None
        self.study_deck_btn = None
        self.chat_ask_btn = None
        self.stepper_box = None
        self.outline_box = None
        self.summary_output = None

    async def initialize(self):
        """Loads available library books into selection menu."""
        all_books = await mongo_db.get_all_books(limit=500, projection={"_id": 0, "id": 1, "title": 1})
        self.books = {}
        for b in all_books:
            b_id = b.get('id') or (str(b.get('_id')) if b.get('_id') else None)
            if b_id:
                self.books[str(b_id)] = b.get('title', 'Untitled')

        try:
            pre_book = app.storage.user.pop('summarize_book_id', None)
            if pre_book:
                self.selected_book_id = str(pre_book)
        except Exception:
            pass

        if self.book_select:
            self.book_select.options = self.books
            if self.selected_book_id and self.selected_book_id in self.books:
                self.book_select.value = self.selected_book_id
            self.book_select.update()

    def _update_stepper(self, stage: int, status_text: str = '', ai_polished: bool = False) -> None:
        self.stepper_stage = stage
        self.stepper_status = status_text
        if self.stepper_box is None:
            return
        self.stepper_box.clear()
        if stage > 0:
            with self.stepper_box:
                render_progress_stepper(stage, status_text, is_ai_polished=ai_polished)

    def _render_outline(self) -> None:
        if self.outline_box is None:
            return
        self.outline_box.clear()
        if self.last_extractive and self.last_extractive.sections:
            with self.outline_box:
                render_outline_and_terms(
                    self.last_extractive,
                    self.selected_book_id if self.source_type == 'book' else None,
                )

    def _set_action_visibility(self, visible: bool) -> None:
        is_book = self.source_type == 'book' and bool(self.selected_book_id)
        if self.copy_btn:
            self.copy_btn.set_visibility(visible)
        if self.polish_btn:
            self.polish_btn.set_visibility(visible and not self.is_ai_polished)
        if self.save_doc_btn:
            self.save_doc_btn.text = 'Save to Book'
            self.save_doc_btn.enable()
            self.save_doc_btn.set_visibility(visible and is_book)
        if self.study_deck_btn:
            self.study_deck_btn.set_visibility(visible and is_book)
        if self.chat_ask_btn:
            self.chat_ask_btn.set_visibility(visible and is_book)
        if self.view_book_btn:
            self.view_book_btn.set_visibility(False)

    def _parse_page_bound(self, val) -> Optional[int]:
        if val is None or str(val).strip() == '':
            return None
        try:
            n = int(float(val))
            return n if n >= 1 else None
        except (TypeError, ValueError):
            return None

    async def _handle_image_upload(self, e) -> None:
        try:
            name = getattr(e, 'name', None) or getattr(getattr(e, 'file', None), 'name', 'image.png')
            content_obj = getattr(e, 'content', None) or getattr(e, 'file', None)
            if hasattr(content_obj, 'read'):
                raw = content_obj.read()
                if hasattr(raw, '__await__'):
                    raw = await raw
            else:
                raw = bytes(content_obj or b'')
            if raw:
                self.uploaded_images.append((str(name), raw))
                self._refresh_uploaded_image_list()
                ui.notify(f'Added {name} for offline OCR', type='info', timeout=1800)
        except Exception as err:
            ui.notify(f'Could not read uploaded image: {err}', type='negative')

    def _clear_uploaded_images(self) -> None:
        self.uploaded_images.clear()
        self._refresh_uploaded_image_list()

    def _refresh_uploaded_image_list(self) -> None:
        if self.image_list_box is None:
            return
        self.image_list_box.clear()
        with self.image_list_box:
            if not self.uploaded_images:
                ui.label('No images queued yet. Upload photos of handouts, textbook pages, or lecture slides.').classes(
                    'text-xs text-slate-600'
                )
            else:
                with ui.row().classes('w-full items-center justify-between gap-2'):
                    ui.label(f'{len(self.uploaded_images)} image(s) ready for OCR').classes('text-xs font-bold text-emerald-700')
                    ui.button('Clear', on_click=self._clear_uploaded_images).props('flat dense no-caps size=xs color=red-7')
                for idx, (fname, _) in enumerate(self.uploaded_images, start=1):
                    ui.label(f'{idx}. {fname}').classes('text-xs text-slate-700 truncate w-full')

    async def generate_quick_summary(self) -> None:
        """Step 1 + Step 2: Instant, deterministic, cited summary with zero LLM latency."""
        self.is_ai_polished = False
        self._set_action_visibility(False)

        if self.source_type == 'book' and not self.selected_book_id:
            ui.notify('Please select a document first', type='warning')
            return
        if self.source_type == 'images' and not self.uploaded_images:
            ui.notify('Please upload at least one image first', type='warning')
            return

        if self.generate_btn:
            self.generate_btn.disable()

        try:
            p_start = self._parse_page_bound(self.page_start_input.value if self.page_start_input else None)
            p_end = self._parse_page_bound(self.page_end_input.value if self.page_end_input else None)
            if p_start and p_end and p_start > p_end:
                p_start, p_end = p_end, p_start

            cache_token = None
            if self.source_type == 'book':
                title = self.books.get(self.selected_book_id, 'Selected Document')
                self._update_stepper(1, f'Reading structure and pages from "{title}"...')
                self.summary_output.content = f'Reading **{title}**...'
                book_doc = await mongo_db.get_book_details(self.selected_book_id)
                if not book_doc:
                    self._update_stepper(0)
                    self.summary_output.content = 'Document record not found in the library database.'
                    return
                local_path = await summarizer_service.resolve_document_file(self.selected_book_id, book_doc)
                if not local_path or not Path(local_path).exists():
                    self._update_stepper(0)
                    self.summary_output.content = f'Could not locate file on disk for **{title}**.'
                    return
                st = Path(local_path).stat()
                cache_token = (self.selected_book_id, st.st_mtime, st.st_size)
                pages = await summarizer_service.extract_structured_content(local_path, max_ocr_pages=30)
            else:
                title = f'Uploaded Notes ({len(self.uploaded_images)} image{"s" if len(self.uploaded_images) != 1 else ""})'
                self._update_stepper(1, f'Running offline RapidOCR on {len(self.uploaded_images)} image(s)...')
                self.summary_output.content = f'Extracting text from **{title}** with offline OCR...'
                pages = await summarizer_service.extract_from_uploaded_images(self.uploaded_images)

            if not pages:
                self._update_stepper(0)
                self.summary_output.content = (
                    f'Could not extract readable text from **{title}**. '
                    'Verify the file has selectable text or clear printed text for OCR.'
                )
                return

            self._update_stepper(2, f'Ranking key points and definitions across {len(pages)} page(s)...')
            result = await summarizer_service.generate_quick_summary(
                pages,
                title=title,
                book_id=self.selected_book_id if self.source_type == 'book' else None,
                mode=self.selected_mode,
                length=self.selected_length,
                page_start=p_start if self.source_type == 'book' else None,
                page_end=p_end if self.source_type == 'book' else None,
                cache_token=cache_token,
            )

            if not result.markdown:
                self._update_stepper(0)
                self.summary_output.content = 'No readable sentences matched the selected page range.'
                return

            self.last_extractive = result
            self.current_summary_text = result.markdown
            self.summary_output.content = result.markdown
            self._render_outline()
            self._update_stepper(
                4,
                f'Instant Quick Summary ready ({result.elapsed_ms} ms) — click "Polish with TARS AI" to rewrite with the local LLM.',
                ai_polished=False,
            )
            self._set_action_visibility(True)
            ui.notify(f'Quick Summary ready in {result.elapsed_ms} ms!', type='positive', timeout=2200)
        except Exception as err:
            logger.error('Quick summary error: %s', err, exc_info=True)
            self._update_stepper(0)
            ui.notify(f'Summarizer error: {err}', type='negative')
        finally:
            if self.generate_btn:
                self.generate_btn.enable()

    async def polish_with_ai(self) -> None:
        """Step 3: Streams a grounded, citation-preserving LLM rewrite over the ranked section extracts."""
        if not self.last_extractive:
            await self.generate_quick_summary()
            if not self.last_extractive:
                return

        if self.polish_btn:
            self.polish_btn.disable()
        if self.generate_btn:
            self.generate_btn.disable()

        summary = self.last_extractive
        book_id = self.selected_book_id if self.source_type == 'book' else None
        messages = summarizer_service.build_grounded_polish_messages(
            self.selected_mode, summary.title, summary, length=self.selected_length
        )
        max_tokens = {'short': 550, 'standard': 950, 'deep': 1400}.get(self.selected_length, 950)

        self._update_stepper(3, f'Polishing {len(summary.sections)} cited section(s) with TARS AI...', ai_polished=True)
        buffer = f'## AI Study Summary: {summary.title}\n\n'
        self.summary_output.content = buffer + '_Generating grounded notes..._'

        try:
            last_render = time.time()
            async for token in tars_engine.stream_response(messages, max_tokens=max_tokens):
                if hasattr(self.summary_output, '_client') and (
                    self.summary_output._client() is None or getattr(self.summary_output._client(), '_deleted', False)
                ):
                    break
                buffer += token
                now = time.time()
                if now - last_render >= 0.04 or token in ('\n', '. ', '? ', '! '):
                    try:
                        self.summary_output.content = summarizer_service.linkify_page_citations(buffer, book_id)
                    except Exception:
                        break
                    last_render = now

            final_md = summarizer_service.linkify_page_citations(buffer, book_id)
            self.summary_output.content = final_md
            self.current_summary_text = final_md
            self.is_ai_polished = True
            self._update_stepper(4, 'Grounded AI Study Summary complete — all citations link to source pages.', ai_polished=True)
            self._set_action_visibility(True)
            ui.notify('AI-polished summary ready!', type='positive')
        except Exception as err:
            if 'deleted' in str(err).lower():
                return
            logger.error('AI polish error: %s', err, exc_info=True)
            self.summary_output.content = summary.markdown
            self._update_stepper(4, 'AI polish unavailable — showing instant Quick Summary.', ai_polished=False)
            ui.notify(f'AI polish failed: {err}', type='negative')
        finally:
            try:
                if self.generate_btn:
                    self.generate_btn.enable()
                if self.polish_btn:
                    self.polish_btn.enable()
            except Exception:
                pass

    async def save_to_document(self) -> None:
        if not self.selected_book_id or not self.current_summary_text:
            ui.notify('No summary text available to save.', type='warning')
            return
        try:
            success = await summarizer_service.save_summary_to_database(self.selected_book_id, self.current_summary_text)
            if success:
                if self.save_doc_btn:
                    self.save_doc_btn.text = 'Saved to Book'
                    self.save_doc_btn.disable()
                if self.view_book_btn:
                    self.view_book_btn.set_visibility(True)
                ui.notify('Summary saved to Book record!', type='positive', duration=5)
            else:
                ui.notify('Failed to save summary to document.', type='negative')
        except Exception as ex:
            ui.notify(f'Error saving: {ex}', type='negative')

    def open_in_planner(self) -> None:
        if self.selected_book_id:
            app.storage.user['planner_book_id'] = self.selected_book_id
        ui.navigate.to('/planner/flashcards')

    def open_in_chat(self) -> None:
        if self.selected_book_id:
            app.storage.user['chat_focus_book_id'] = self.selected_book_id
            app.storage.user['chat_focus_book_title'] = self.books.get(self.selected_book_id, 'Selected Document')
        ui.navigate.to('/chat')

    def _copy_summary(self) -> None:
        safe_js_str = json.dumps(self.current_summary_text or '')
        ui.run_javascript(f'navigator.clipboard.writeText({safe_js_str});')
        ui.notify('Summary copied to clipboard!', type='positive')

    def _switch_source(self, src: str) -> None:
        self.source_type = src
        if self.book_controls_box:
            self.book_controls_box.set_visibility(src == 'book')
        if self.image_controls_box:
            self.image_controls_box.set_visibility(src == 'images')

    def _on_mode_change(self, e) -> None:
        self.selected_mode = e.value
        if self.mode_desc_label:
            self.mode_desc_label.set_text(SUMMARY_MODE_DESCRIPTIONS.get(self.selected_mode, ''))

    def build_ui(self) -> None:
        """Constructs the upgraded responsive Summarizer UI."""
        drawer = sidebar()
        header(drawer_reference=drawer)

        with ui.column().classes('libre-page-shell w-full max-w-[1600px] mx-auto'):
            with ui.column().classes('gap-1 sm:mb-7'):
                ui.label('Document Summarizer').classes('text-2xl sm:text-3xl font-black text-slate-900 tracking-tight')
                ui.label(
                    'Instant cited summaries from library books or photographed notes — with optional grounded TARS AI polish.'
                ).classes('hidden sm:block text-xs sm:text-sm text-slate-600')

            with ui.row().classes('w-full gap-2 sm:gap-7 items-start flex-col lg:flex-row'):
                # LEFT: Controls Card
                with ui.card().classes(
                    'w-full lg:w-88 lg:shrink-0 p-2.5 sm:p-5 rounded-2xl sm:rounded-3xl bg-white border border-slate-200 shadow-sm gap-2 sm:gap-3.5'
                ):
                    # Source Switcher: Library Book vs Image / Notes OCR
                    ui.toggle(
                        {'book': 'Library Book', 'images': 'Image / Notes OCR'},
                        value=self.source_type,
                        on_change=lambda e: self._switch_source(e.value),
                    ).props('unelevated spread no-caps toggle-color=indigo color=slate-100 text-color=slate-700').classes(
                        'w-full rounded-xl border border-slate-200 libre-toggle-target'
                    )

                    # Book selector + optional page range
                    with ui.column().classes('w-full gap-2.5') as self.book_controls_box:
                        init_val = self.selected_book_id if (self.selected_book_id and self.selected_book_id in self.books) else None
                        self.book_select = ui.select(
                            self.books,
                            label='Choose from Library',
                            with_input=True,
                            value=init_val,
                            on_change=lambda e: setattr(self, 'selected_book_id', e.value),
                        ).props('outlined rounded dense').classes('w-full text-sm libre-field-target')

                        with ui.expansion('Page range', icon='description').classes(
                            'libre-disclosure w-full rounded-xl border border-slate-200'
                        ).props('dense'), ui.row().classes('w-full gap-2 px-2 pb-2'):
                            self.page_start_input = ui.number(label='From page', min=1, format='%.0f').props(
                                'outlined dense rounded placeholder="All"'
                            ).classes('flex-1 min-w-24 text-sm')
                            self.page_end_input = ui.number(label='To page', min=1, format='%.0f').props(
                                'outlined dense rounded placeholder="All"'
                            ).classes('flex-1 min-w-24 text-sm')

                    # Image OCR upload panel
                    with ui.column().classes('w-full gap-2') as self.image_controls_box:
                        ui.upload(
                            label='Drop or tap to add PNG / JPG / WebP',
                            multiple=True,
                            auto_upload=True,
                            on_upload=self._handle_image_upload,
                        ).props('accept=".png,.jpg,.jpeg,.webp,.bmp" flat bordered color=indigo').classes('w-full rounded-xl')
                        self.image_list_box = ui.column().classes('w-full gap-1')
                        self._refresh_uploaded_image_list()
                    self.image_controls_box.set_visibility(False)

                    with ui.expansion('Summary options', icon='tune').classes(
                        'libre-disclosure w-full rounded-xl border border-slate-200'
                    ).props('dense'), ui.column().classes('w-full p-2 sm:p-4 gap-2'):
                        ui.separator().classes('opacity-50')

                        # Study Mode + dynamic description
                        ui.label('Study Mode').classes('font-bold text-xs text-slate-600 uppercase tracking-wider')
                        self.mode_select = ui.select(
                            SUMMARY_MODES,
                            value=self.selected_mode,
                            label='Output Style',
                            on_change=self._on_mode_change,
                        ).props('outlined rounded dense').classes('w-full text-sm')
                        self.mode_desc_label = ui.label(SUMMARY_MODE_DESCRIPTIONS[self.selected_mode]).classes(
                            'text-xs text-slate-600 leading-snug'
                        )

                        # Summary Length control
                        ui.label('Length').classes('font-bold text-xs text-slate-600 uppercase tracking-wider')
                        ui.toggle(
                            SUMMARY_LENGTHS,
                            value=self.selected_length,
                            on_change=lambda e: setattr(self, 'selected_length', e.value),
                        ).props('unelevated spread no-caps toggle-color=indigo color=slate-100 text-color=slate-700').classes(
                            'w-full rounded-xl border border-slate-200'
                        )

                    # Primary Action: Instant Quick Summary (no LLM wait)
                    self.generate_btn = ui.button(
                        'Generate Quick Summary',
                        icon='bolt',
                        on_click=self.generate_quick_summary,
                    ).props('unelevated rounded-xl color=indigo no-caps data-testid="summarizer-generate-btn"').classes(
                        'w-full min-h-[44px] font-bold shadow-md mt-1'
                    )

                # RIGHT: Output Card
                with ui.card().classes(
                    'w-full flex-1 min-w-0 p-3 sm:p-6 md:p-7 sm:min-h-[420px] rounded-2xl sm:rounded-3xl bg-white border border-slate-200 shadow-sm'
                ):
                    # Top toolbar
                    with ui.row().classes('w-full justify-between items-center mb-3 pb-3 border-b border-slate-100 flex-wrap gap-2'):
                        with ui.row().classes('items-center gap-2'):
                            ui.icon('summarize', size='sm').classes('text-indigo-600')
                            ui.label('Study Summary Output').classes('text-xs font-bold text-slate-600 uppercase tracking-widest')

                        with ui.row().classes('items-center gap-2 flex-wrap'):
                            self.polish_btn = ui.button(
                                'Polish with TARS AI',
                                icon='auto_awesome',
                                on_click=self.polish_with_ai,
                            ).props('unelevated rounded-lg color=deep-purple no-caps size=sm data-testid="summarizer-polish-btn"').classes(
                                'min-h-[36px] text-xs font-bold'
                            )
                            self.polish_btn.set_visibility(False)

                            self.view_book_btn = ui.button(
                                'View on Book Page',
                                icon='open_in_new',
                                on_click=lambda: ui.navigate.to(f'/book/{self.selected_book_id}'),
                            ).props('unelevated rounded-lg color=indigo no-caps size=sm').classes('min-h-[36px] text-xs font-bold')
                            self.view_book_btn.set_visibility(False)

                            self.save_doc_btn = ui.button(
                                'Save to Book',
                                icon='save',
                                on_click=self.save_to_document,
                            ).props('unelevated rounded-lg color=positive no-caps size=sm').classes('min-h-[36px] text-xs font-bold')
                            self.save_doc_btn.set_visibility(False)

                            self.study_deck_btn = ui.button(
                                'Create Flashcards',
                                icon='school',
                                on_click=self.open_in_planner,
                            ).props('outline rounded-lg color=purple no-caps size=sm').classes('min-h-[36px] text-xs font-bold')
                            self.study_deck_btn.set_visibility(False)

                            self.chat_ask_btn = ui.button(
                                'Ask TARS',
                                icon='smart_toy',
                                on_click=self.open_in_chat,
                            ).props('outline rounded-lg color=indigo no-caps size=sm').classes('min-h-[36px] text-xs font-bold')
                            self.chat_ask_btn.set_visibility(False)

                            self.copy_btn = ui.button(
                                'Copy',
                                icon='content_copy',
                                on_click=self._copy_summary,
                            ).props('outline rounded-lg color=grey-7 no-caps size=sm').classes('min-h-[36px] text-xs font-bold')
                            self.copy_btn.set_visibility(False)

                    # Live 3-stage stepper
                    self.stepper_box = ui.column().classes('w-full')

                    # Outline + Key Terms panel
                    self.outline_box = ui.column().classes('w-full mb-4')

                    # Summary markdown reading area
                    self.summary_output = ui.markdown(
                        "### Ready to Summarize\n\n"
                        "Pick a **Library Book** (whole book or page range) or upload **Images / Notes (OCR)** on the left, "
                        "then click **Generate Quick Summary** for an instant, page-cited breakdown.\n\n"
                        "- **Instant Quick Summary (No AI)**: Ranks the most important points in every chapter with clickable `[p. N]` citations in milliseconds.\n"
                        "- **Polish with TARS AI (Optional)**: Rewrites those verified chapter points into cohesive study notes without hallucinating.\n"
                        "- **Offline Image OCR**: Reads printed handouts, lecture slides, and textbook photos (PNG, JPG, WebP)."
                    ).classes('prose max-w-none text-slate-700 leading-relaxed text-sm md:text-base break-words overflow-x-auto')


async def summarizer_page():
    """Route handler for /summarizer."""
    app.storage.client['page_path'] = '/summarizer'
    tool = SummarizerTool()
    await tool.initialize()
    tool.build_ui()
