"""Dedicated full-page controller for /planner/multiple-choice and /planner/flashcards."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from nicegui import app, ui

from components.flashcard_carousel import FlashcardCarousel
from components.header import header
from components.practice_quiz import PracticeQuizView
from components.sidebar import sidebar
from components.study_mode_panels import (
    open_leave_confirm_dialog,
    render_generation_error_panel,
    render_topic_unavailable_panel,
)
from components.study_source_setup import render_study_setup_view
from core.database.mongo_manager import mongo_db
from core.services.planner_service import planner_service
from core.services.quiz_attempt import QuizAttempt
from core.services.quiz_generation import DEFAULT_QUIZ_QUESTIONS


_STAGED_TOPIC_UPLOADS: Dict[str, Dict[str, Any]] = {}


def stage_topic_upload(task_id: str, filename: str, content: bytes) -> None:
    """Temporarily stage uploaded document bytes for a newly created topic."""
    if len(_STAGED_TOPIC_UPLOADS) >= 32:
        _STAGED_TOPIC_UPLOADS.pop(next(iter(_STAGED_TOPIC_UPLOADS)), None)
    _STAGED_TOPIC_UPLOADS[str(task_id)] = {'filename': filename, 'content': content}


def pop_staged_topic_upload(task_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Consume any uploaded document staged during topic creation."""
    if not task_id:
        return None
    return _STAGED_TOPIC_UPLOADS.pop(str(task_id), None)


class StudyModePage:
    """Dedicated full-page experience for either Multiple Choice Q&A ('quiz') or Flashcard ('flashcards')."""

    def __init__(self, mode: str, topic_id: Optional[str] = None):
        self.mode = mode  # 'quiz' | 'flashcards'
        self.requested_topic_id = topic_id.strip() if isinstance(topic_id, str) and topic_id.strip() else None
        self.is_quiz = mode == 'quiz'
        self.page_title = 'Multiple Choice Q&A' if self.is_quiz else 'Flashcard'
        self.page_route = '/planner/multiple-choice' if self.is_quiz else '/planner/flashcards'

        self.client = None
        self.user_id: Optional[str] = None
        self.tasks: List[Dict[str, Any]] = []
        self.task_decks: Dict[str, Dict[str, Any]] = {}
        self.active_topic: Optional[Dict[str, Any]] = None
        self.active_deck: Optional[Dict[str, Any]] = None

        self.library_options: Dict[str, str] = {}
        self.library_select = None
        self.source_kind: Optional[str] = None
        self.source_payload: Any = None
        self.source_label: str = ''
        self.count_value: int = DEFAULT_QUIZ_QUESTIONS if self.is_quiz else 15
        self.count_valid: bool = True

        self.save_step_open: bool = False
        self.is_generating: bool = False
        self._submitting: bool = False
        self._cancel_event: Optional[threading.Event] = None
        self._gen_task: Optional[asyncio.Task] = None
        self._status_label = None
        self._status_msg: str = ''

        self.quiz_attempt: Optional[QuizAttempt] = None
        self._active_carousel: Optional[FlashcardCarousel] = None
        self._active_quiz_view: Optional[PracticeQuizView] = None
        self.main_container = None
        self.header_meta_container = None
        self.saved_bar_container = None

    def _has_saved_for_mode(self, deck: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(deck, dict):
            return False
        if self.is_quiz:
            quiz = deck.get('quiz')
            return bool(isinstance(quiz, dict) and quiz.get('questions'))
        return bool(deck.get('cards'))

    def _deactivate_carousel(self):
        if self._active_carousel is not None:
            self._active_carousel.deactivate()
            self._active_carousel = None
        if self._active_quiz_view is not None:
            self._active_quiz_view.deactivate()
            self._active_quiz_view = None

    def _cleanup_on_disconnect(self):
        self._deactivate_carousel()
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._gen_task is not None and not self._gen_task.done():
            self._gen_task.cancel()
        self.source_payload = None
        self.is_generating = False
        self._submitting = False

    def safe_notify(self, message: str, type: str = 'info', **kwargs):
        try:
            client = self.client or ui.context.client
            if client and getattr(client, 'has_socket_connection', False):
                with client:
                    ui.notify(message, type=type, **kwargs)
            else:
                ui.notify(message, type=type, **kwargs)
        except Exception:
            pass

    async def init(self):
        try:
            if mongo_db.db is None:
                await mongo_db.initialize()
            uid = app.storage.user.get('user_id')
            if not uid:
                ui.navigate.to('/login')
                return
            self.user_id = str(uid)
            await self._load_user_topics()

            staged_upload = None
            if self.requested_topic_id:
                match = next((t for t in self.tasks if t.get('id') == self.requested_topic_id), None)
                if not match:
                    self._render_topic_unavailable()
                    return
                self.active_topic = match
                self.active_deck = self.task_decks.get(match['id'])
                staged_upload = pop_staged_topic_upload(match.get('id'))
                if staged_upload:
                    self.source_kind = 'upload'
                    self.source_payload = staged_upload
                    self.source_label = staged_upload.get('filename') or 'Uploaded document'

            self._render_header_meta()
            self._render_saved_bar()

            has_handoff = bool(staged_upload or app.storage.user.get('planner_book_id'))
            if (
                self.active_topic
                and not self._has_saved_for_mode(self.active_deck)
                and not has_handoff
                and self.active_topic.get('linked_book_id')
            ):
                self.source_kind = 'library'
                self.source_payload = str(self.active_topic['linked_book_id'])
                self.source_label = str(self.active_topic.get('linked_book_title') or 'Selected Document')

            if self.active_topic and self._has_saved_for_mode(self.active_deck) and not has_handoff:
                self._render_saved_study_view()
            else:
                self._render_setup_view()
        except Exception as e:
            print(f'Error initializing {self.page_title}: {e}')
            if self.main_container:
                self.main_container.clear()
                with self.main_container:
                    ui.label('Error loading study page. Please refresh.').classes('text-rose-700 font-semibold')

    async def _load_user_topics(self):
        self.tasks = await mongo_db.get_tasks(user_id=self.user_id)
        task_ids = [t['id'] for t in self.tasks if t.get('id')]
        self.task_decks = await planner_service.get_decks_for_tasks(task_ids) if task_ids else {}

    def _render_topic_unavailable(self):
        self._deactivate_carousel()
        if self.saved_bar_container:
            self.saved_bar_container.clear()
        if self.header_meta_container:
            self.header_meta_container.clear()
        if not self.main_container:
            return
        self.main_container.clear()
        with self.main_container:
            render_topic_unavailable_panel()

    def _handle_back_to_planner(self):
        if self.is_generating:
            open_leave_confirm_dialog(
                title='Cancel generation before leaving?',
                body='Study material is currently being generated. Leaving now will cancel this run.',
                confirm_label='Cancel and leave',
                confirm_color='negative',
                on_confirm=lambda: self._cancel_active_generation(notify=False),
            )
            return
        if self.is_quiz and self.quiz_attempt is not None and not self.quiz_attempt.completed:
            open_leave_confirm_dialog(
                title='Leave current quiz attempt?',
                body='Leaving this page ends your in-progress attempt. Your saved quiz remains available in the Study Planner.',
                confirm_label='Leave quiz',
                confirm_color='indigo',
                on_confirm=lambda: setattr(self, 'quiz_attempt', None),
            )
            return
        ui.navigate.to('/planner')

    def _render_header_meta(self):
        if not self.header_meta_container:
            return
        self.header_meta_container.clear()
        with self.header_meta_container:
            if self.active_topic:
                with ui.row().classes('items-center gap-2 flex-wrap'):
                    ui.label(f"Topic: {self.active_topic['title']}").props('data-testid="active-topic-pill"').classes(
                        'text-xs font-bold text-indigo-800 bg-indigo-50 border border-indigo-200/80 px-2.5 py-1 rounded-lg break-words'
                    )

    def _render_saved_bar(self):
        if not self.saved_bar_container:
            return
        self.saved_bar_container.clear()
        saved_topics = [t for t in self.tasks if self._has_saved_for_mode(self.task_decks.get(t['id']))]
        if not saved_topics:
            return

        with self.saved_bar_container:
            with ui.card().classes('w-full p-3.5 sm:p-4 rounded-2xl bg-white border border-slate-200/90 shadow-xs flex flex-col gap-2'):
                label = 'Saved Quizzes in Your Topics' if self.is_quiz else 'Saved Flashcard Decks in Your Topics'
                ui.label(label).classes('text-xs font-extrabold uppercase tracking-wide text-slate-600')
                with ui.row().classes('w-full items-center gap-2 flex-wrap'):
                    for t in saved_topics:
                        tid = t['id']
                        deck = self.task_decks.get(tid) or {}
                        count = len((deck.get('quiz') or {}).get('questions') or []) if self.is_quiz else len(deck.get('cards') or [])
                        is_current = bool(self.active_topic and self.active_topic.get('id') == tid)
                        unit = 'Q' if self.is_quiz else 'cards'
                        url = f'{self.page_route}?{urlencode({"topic": tid})}'

                        def make_saved_nav(dest: str):
                            return lambda: ui.navigate.to(dest)

                        ui.button(
                            f"{t['title']} ({count} {unit})",
                            icon='quiz' if self.is_quiz else 'style',
                            on_click=make_saved_nav(url),
                        ).props(
                            f'{"unelevated color=indigo" if is_current else "outline color=grey-8"} dense rounded-xl size=sm'
                        ).classes('font-semibold px-3 min-h-[38px]')

    def _render_saved_study_view(self):
        self._deactivate_carousel()
        if not self.main_container or not self.active_topic or not self.active_deck:
            return
        self.main_container.clear()
        task_id = self.active_topic['id']

        def make_cross_mode_handoff(book_id: str, target_route: str):
            def go():
                app.storage.user['planner_book_id'] = book_id
                ui.navigate.to(f'{target_route}?{urlencode({"topic": task_id})}')
            return go

        with self.main_container:
            if self.is_quiz:
                quiz = self.active_deck['quiz']

                def on_attempt_change(attempt: Optional[QuizAttempt]):
                    self.quiz_attempt = attempt

                def on_attempt_complete(correct: int, total: int, is_missed_only: bool):
                    if is_missed_only or total <= 0:
                        return
                    pct = round((correct / total) * 100)
                    quiz['last_score'] = {'correct': correct, 'total': total, 'percent': pct}
                    asyncio.create_task(planner_service.record_quiz_score(task_id, correct, total))

                quiz_book_id = quiz.get('source_book_id')
                cross_cb = make_cross_mode_handoff(quiz_book_id, '/planner/flashcards') if quiz_book_id else None
                self._active_quiz_view = PracticeQuizView(
                    quiz,
                    attempt=self.quiz_attempt,
                    on_attempt_change=on_attempt_change,
                    on_attempt_complete=on_attempt_complete,
                    on_generate_new=lambda: self._render_setup_view(),
                    on_cross_mode=cross_cb,
                )
            else:
                cards = self.active_deck['cards']
                coverage = self.active_deck.get('coverage') or {}
                deck_book_id = self.active_deck.get('source_book_id')
                with ui.column().classes('w-full max-w-2xl mx-auto items-center gap-3'):
                    if coverage.get('readable_units'):
                        sources = {(c['source']['kind'], c['source']['number']) for c in cards if c.get('source')}
                        if sources:
                            kind = next(iter(sources))[0]
                            unit_label = {'page': 'pages', 'slide': 'slides'}.get(kind, 'sections')
                            readable = coverage['readable_units']
                            summary = f'{len(cards)} cards from {len(sources)} of {readable} readable {unit_label}'
                            total_pages = coverage.get('total_pages', readable)
                            if total_pages > readable:
                                summary += f' · {total_pages - readable} pages with insufficient readable text'
                            ui.label(summary).classes('text-center text-xs text-slate-600')

                    self._active_carousel = FlashcardCarousel(cards, is_active=lambda: True, source_book_id=deck_book_id)

                    with ui.row().classes('w-full justify-center items-center gap-3 flex-wrap pt-3'):
                        ui.button('Generate new flashcards', icon='refresh', on_click=lambda: self._render_setup_view()).props(
                            'outline rounded-xl color=grey-8 size=md data-testid="fc-regenerate-btn"'
                        ).classes('font-semibold min-h-[44px] px-4')
                        if deck_book_id:
                            ui.button(
                                'Generate Q&A from same book',
                                icon='quiz',
                                on_click=make_cross_mode_handoff(deck_book_id, '/planner/multiple-choice'),
                            ).props('flat rounded-xl color=indigo size=md data-testid="fc-cross-mode-btn"').classes(
                                'font-semibold min-h-[44px] px-3'
                            )

    def _render_setup_view(self):
        self._deactivate_carousel()
        if not self.main_container:
            return
        self.save_step_open = False
        self.main_container.clear()
        with self.main_container:
            render_study_setup_view(self)
        ui.timer(0.05, self._populate_library_dropdown, once=True)

    async def _populate_library_dropdown(self):
        try:
            all_books = await mongo_db.get_all_books(limit=1000)
            options: Dict[str, str] = {}
            for b in all_books:
                b_id = b.get('id') or (str(b.get('_id')) if b.get('_id') else None)
                if not b_id:
                    continue
                title = (b.get('title') or 'Untitled Document').strip()
                ftype = (b.get('file_type') or '').upper()
                options[str(b_id)] = f'{title} [{ftype}]' if ftype else title

            sorted_options = dict(sorted(options.items(), key=lambda item: item[1].lower()))
            self.library_options = sorted_options
            if self.library_select:
                if sorted_options:
                    self.library_select.options = sorted_options
                    self.library_select.update()
                    pre_book_id = None
                    try:
                        pre_book_id = app.storage.user.pop('planner_book_id', None)
                    except Exception:
                        pass
                    if pre_book_id and str(pre_book_id) in sorted_options:
                        self.library_select.value = str(pre_book_id)
                        self.library_select.update()
                    elif self.source_kind == 'library' and str(self.source_payload) in sorted_options:
                        self.library_select.value = str(self.source_payload)
                        self.library_select.update()
                else:
                    self.library_select.options = {'none': 'No library documents found'}
                    self.library_select.value = 'none'
                    self.library_select.disable()
                    self.library_select.update()
        except Exception as e:
            print(f'Error loading library items: {e}')

    def _render_generating_view(self):
        self._deactivate_carousel()
        if not self.main_container:
            return
        self.main_container.clear()
        unit = 'questions' if self.is_quiz else 'flashcards'
        topic_name = self.active_topic['title'] if self.active_topic else 'Study Topic'

        with self.main_container:
            with ui.card().classes(
                'w-full max-w-lg mx-auto p-6 sm:p-8 rounded-2xl bg-white border border-slate-200/90 '
                'shadow-sm items-center text-center gap-3'
            ):
                with ui.element('div').classes('p-4 rounded-2xl bg-indigo-50 border border-indigo-100'):
                    ui.spinner('dots', size='3em', color='indigo')
                ui.label(f'Generating up to {self.count_value} {unit}').classes('text-lg sm:text-xl font-black text-slate-900')
                ui.label(f'Topic: {topic_name}').classes('text-xs font-semibold text-slate-600 break-words')
                self._status_label = ui.label(self._status_msg).props(
                    'role="status" aria-live="polite" data-testid="generation-status"'
                ).classes('text-xs sm:text-sm font-semibold text-indigo-700 px-3 py-1.5 bg-indigo-50 border border-indigo-100 rounded-xl break-words')
                ui.button(
                    'Cancel Generation', icon='close', on_click=lambda: self._cancel_active_generation(notify=True)
                ).props('flat color=negative rounded-xl size=md data-testid="cancel-generation-btn"').classes('font-bold min-h-[44px] mt-2')

    def _cancel_active_generation(self, *, notify: bool = True):
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._gen_task is not None and not self._gen_task.done():
            self._gen_task.cancel()
        self.is_generating = False
        self._submitting = False
        if notify:
            self.safe_notify('Generation cancelled.', type='info')
            if self.active_topic and self._has_saved_for_mode(self.active_deck):
                self._render_saved_study_view()
            else:
                self._render_setup_view()

    async def _start_generation(self):
        if not self.active_topic:
            self._submitting = False
            return
        task_id = self.active_topic['id']
        self.is_generating = True
        self._cancel_event = threading.Event()
        self._status_msg = (
            'Reading the document and building practice questions...'
            if self.is_quiz
            else 'Reading the document and finding study material...'
        )
        self._render_generating_view()
        self._gen_task = asyncio.create_task(self._run_generation(task_id))

    async def _run_generation(self, task_id: str):
        client = self.client or ui.context.client
        cancel_event = self._cancel_event or threading.Event()

        def update_status(msg: str):
            self._status_msg = msg
            if self._status_label is not None:
                try:
                    self._status_label.text = msg
                except Exception:
                    pass

        file_obj = self.source_payload
        source_book_id: Optional[str] = None
        if self.source_kind == 'library':
            book_id = str(self.source_payload).strip()
            source_book_id = book_id
            try:
                book_doc = await mongo_db.get_book_details(book_id)
                resolved = mongo_db.books.resolve_document_path(book_id, book_doc)
                if not resolved or not Path(resolved).exists():
                    self._finish_with_error('Could not locate the physical file for this document.')
                    return
                file_obj = resolved
            except Exception as ex:
                self._finish_with_error(f'Error resolving document: {ex}')
                return

        try:
            gen_fn = planner_service.generate_quiz if self.is_quiz else planner_service.generate_deck
            success, message = await gen_fn(
                task_id,
                file_obj,
                on_status=update_status,
                cancel_event=cancel_event,
                quantity=self.count_value,
                source_book_id=source_book_id,
            )
        except asyncio.CancelledError:
            return
        except Exception as ex:
            success, message = False, str(ex)

        if cancel_event.is_set():
            return

        self.is_generating = False
        self._submitting = False

        if success:
            await self._load_user_topics()
            self.active_deck = self.task_decks.get(task_id)
            if self._has_saved_for_mode(self.active_deck):
                if self.is_quiz:
                    self.quiz_attempt = None
                try:
                    if client and getattr(client, 'has_socket_connection', False):
                        with client:
                            ui.notify(message, type='positive')
                            self._render_header_meta()
                            self._render_saved_bar()
                            self._render_saved_study_view()
                except Exception:
                    pass
                return

        self._finish_with_error(message or 'Could not generate study material from this document.')

    def _finish_with_error(self, message: str):
        self.is_generating = False
        self._submitting = False
        client = self.client or ui.context.client
        has_saved = bool(self.active_topic and self._has_saved_for_mode(self.active_deck))

        def render_err():
            if not self.main_container:
                return
            self._render_header_meta()
            self._render_saved_bar()
            self.main_container.clear()

            def choose_other_source():
                self.source_kind = None
                self.source_payload = None
                self.source_label = ''
                self._render_setup_view()

            with self.main_container:
                render_generation_error_panel(
                    is_quiz=self.is_quiz,
                    message=message,
                    can_retry=bool(self.source_kind and self.source_payload and self.active_topic),
                    has_saved=has_saved,
                    on_choose_other=choose_other_source,
                    on_retry=lambda: asyncio.create_task(self._start_generation()),
                    on_open_saved=self._render_saved_study_view,
                )

        try:
            if client and getattr(client, 'has_socket_connection', False):
                with client:
                    render_err()
            else:
                render_err()
        except Exception:
            pass

    def build_ui(self):
        self.client = ui.context.client
        if self.client is not None:
            self.client.on_disconnect(self._cleanup_on_disconnect)

        drawer = sidebar()
        header(drawer_reference=drawer)

        with ui.column().classes('libre-page-shell max-w-[1200px] gap-2 sm:gap-4'):
            with ui.row().classes('w-full items-center justify-between gap-2 flex-wrap'):
                ui.button('Back to Study Planner', icon='arrow_back', on_click=self._handle_back_to_planner).props(
                    'flat rounded-xl color=indigo size=sm data-testid="back-to-planner-btn"'
                ).classes('font-bold min-h-[44px]')

            with ui.column().classes('w-full gap-1'):
                ui.element('h1').classes(
                    'text-2xl sm:text-3xl font-black text-slate-900 tracking-tight m-0'
                )._props['innerHTML'] = self.page_title
                subtitle = (
                    'Generate 1 to 30 offline multiple-choice questions from any library book or uploaded file.'
                    if self.is_quiz
                    else 'Generate offline 3D flashcards from any library book or uploaded file.'
                )
                ui.label(subtitle).classes('hidden sm:block text-sm text-slate-600')
                self.header_meta_container = ui.row().classes('w-full items-center gap-2 mt-1')

            self.saved_bar_container = ui.column().classes('w-full')
            self.main_container = ui.column().classes('w-full mt-1')
