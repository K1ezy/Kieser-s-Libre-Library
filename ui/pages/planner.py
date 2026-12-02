"""Study Planner hub (/planner) and route entry points for dedicated study pages."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from nicegui import app, ui

from components.flashcard_carousel import FlashcardCarousel  # noqa: F401
from components.header import header
from components.sidebar import sidebar
from components.study_source_setup import suggest_topic_title as _suggest_topic_title  # noqa: F401
from core.database.mongo_manager import mongo_db
from core.services.planner_service import planner_service
from ui.pages.planner_study_mode import StudyModePage


class StudyPlannerPage:
    """Study Planner hub with two prominent entry cards (Multiple Choice Q&A, Flashcard) and topic list."""

    def __init__(self):
        self.tasks: List[Dict[str, Any]] = []
        self.task_decks: Dict[str, Dict[str, Any]] = {}
        self.container = None
        self.add_dialog = None
        self.client = None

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
            if uid:
                self.tasks = await mongo_db.get_tasks(user_id=uid)
                task_ids = [t['id'] for t in self.tasks if t.get('id')]
                self.task_decks = await planner_service.get_decks_for_tasks(task_ids) if task_ids else {}
                self.render_dashboard()
            else:
                ui.navigate.to('/login')
        except Exception as e:
            print(f'Error initializing planner: {e}')
            if self.container:
                self.container.clear()
                with self.container:
                    ui.label('Error loading planner tasks. Please refresh.').classes('text-red-500 font-semibold')

    async def add_task(self, title: str, date: str):
        if not title or not title.strip():
            self.safe_notify('Topic name cannot be empty.', type='warning')
            return
        try:
            uid = app.storage.user.get('user_id')
            if not uid:
                self.safe_notify('Authentication required.', type='warning')
                return
            created = await mongo_db.add_task(title=title.strip(), due_date=date or '', user_id=uid)
            if self.add_dialog:
                self.add_dialog.close()
            if created:
                self.safe_notify('Topic added successfully!', type='positive')
                await self.init()
            else:
                self.safe_notify('Could not add topic.', type='negative')
        except Exception as e:
            self.safe_notify(f'Could not add topic: {e}', type='negative')

    async def delete_task(self, task_id: str):
        try:
            success = await mongo_db.delete_task(task_id)
            if success:
                self.task_decks.pop(task_id, None)
                self.safe_notify('Topic and associated study materials deleted.', type='info')
                await self.init()
            else:
                self.safe_notify('Failed to delete topic.', type='negative')
        except Exception as e:
            self.safe_notify(f'Error deleting topic: {e}', type='negative')

    def render_dashboard(self):
        if not self.container:
            return
        client = self.client or ui.context.client
        if client and getattr(client, 'has_socket_connection', False):
            with client:
                self._do_render_dashboard()
        else:
            self._do_render_dashboard()

    def _do_render_dashboard(self):
        self.container.clear()
        with self.container:
            with ui.row().classes('w-full justify-between items-center mb-6 flex-wrap gap-4'):
                with ui.column().classes('gap-1 min-w-0'):
                    ui.element('h1').classes('text-2xl sm:text-3xl md:text-4xl font-black text-slate-900 tracking-tight m-0')._props['innerHTML'] = 'Study Planner'
                    ui.label('Choose a study mode to generate offline practice material from any document, or manage your topics below.').classes(
                        'text-xs sm:text-sm text-slate-600'
                    )

                ui.button('New Topic', icon='add', on_click=self.open_add_dialog)\
                    .props('outline rounded-xl color=indigo size=md data-testid="planner-new-topic-btn"')\
                    .classes('font-bold min-h-[44px] px-4')

            # Two Prominent Study Mode Entry Cards (Always visible above topic list: Multiple Choice Q&A, then Flashcard)
            with ui.grid().classes('w-full grid-cols-1 md:grid-cols-2 gap-4 sm:gap-6 mb-8'):
                with ui.card().props('data-testid="planner-entry-multiple-choice"').classes(
                    'p-5 sm:p-6 rounded-2xl sm:rounded-3xl bg-white border border-indigo-200/80 '
                    'shadow-sm hover:shadow-md transition-shadow flex flex-col justify-between gap-4'
                ):
                    with ui.row().classes('items-start gap-3.5 w-full flex-nowrap'):
                        with ui.element('div').classes('p-3 rounded-2xl bg-indigo-50 border border-indigo-100 shrink-0'):
                            ui.icon('quiz', size='md').classes('text-indigo-600')
                        with ui.column().classes('gap-1 min-w-0 flex-1'):
                            ui.label('Multiple Choice Q&A').classes('text-lg sm:text-xl font-black text-slate-900 tracking-tight')
                            ui.label(
                                'Test yourself with 1 to 30 three-choice questions built directly from your reading, '
                                'with instant source-backed feedback and missed-question review.'
                            ).classes('text-xs sm:text-sm text-slate-600 leading-relaxed')

                    with ui.row().classes('w-full justify-start pt-1'):
                        ui.button('Open Multiple Choice Q&A', icon='arrow_forward').props(
                            'unelevated rounded-xl color=indigo size=md href="/planner/multiple-choice" data-testid="planner-open-mc-btn"'
                        ).classes('font-bold min-h-[44px] px-5 shadow-xs')

                with ui.card().props('data-testid="planner-entry-flashcards"').classes(
                    'p-5 sm:p-6 rounded-2xl sm:rounded-3xl bg-white border border-slate-200/90 '
                    'shadow-sm hover:shadow-md transition-shadow flex flex-col justify-between gap-4'
                ):
                    with ui.row().classes('items-start gap-3.5 w-full flex-nowrap'):
                        with ui.element('div').classes('p-3 rounded-2xl bg-purple-50 border border-purple-100 shrink-0'):
                            ui.icon('style', size='md').classes('text-purple-600')
                        with ui.column().classes('gap-1 min-w-0 flex-1'):
                            ui.label('Flashcard').classes('text-lg sm:text-xl font-black text-slate-900 tracking-tight')
                            ui.label(
                                'Review key definitions and fill-in-the-blank facts with interactive 3D flip cards '
                                'and source page references from any library book or upload.'
                            ).classes('text-xs sm:text-sm text-slate-600 leading-relaxed')

                    with ui.row().classes('w-full justify-start pt-1'):
                        ui.button('Open Flashcard', icon='arrow_forward').props(
                            'unelevated rounded-xl color=indigo size=md href="/planner/flashcards" data-testid="planner-open-fc-btn"'
                        ).classes('font-bold min-h-[44px] px-5 shadow-xs')

            with ui.row().classes('w-full justify-between items-center mb-3 gap-2 flex-wrap'):
                ui.label('Your Study Topics').classes('text-base sm:text-lg font-extrabold text-slate-800')
                if self.tasks:
                    ui.label(f'{len(self.tasks)} {"topic" if len(self.tasks) == 1 else "topics"}').classes(
                        'text-xs font-semibold text-slate-600'
                    )

            if not self.tasks:
                with ui.column().classes(
                    'w-full items-center py-10 sm:py-12 text-center bg-white border border-dashed '
                    'border-slate-300 rounded-3xl p-5 sm:p-8 shadow-xs gap-2'
                ):
                    ui.label('No Study Topics Yet').classes('text-slate-800 text-base sm:text-lg font-bold')
                    ui.label(
                        'Start directly with Multiple Choice Q&A or Flashcard above—you can name a topic when you save—or create a topic now.'
                    ).classes('text-slate-600 text-xs sm:text-sm max-w-md mb-2')

                    with ui.row().classes('items-center justify-center gap-2 mb-3 flex-wrap'):
                        ui.label('Try:').classes('text-xs font-bold text-slate-600')
                        for sample in ['CS 413 Software Engineering', 'Data Structures & Algorithms', 'Database Systems (SQL)']:
                            def make_sample_click(t_name=sample):
                                async def fill_sample():
                                    await self.add_task(t_name, datetime.now().strftime('%Y-%m-%d'))
                                return fill_sample
                            ui.button(sample, on_click=make_sample_click(sample)).props(
                                'flat dense rounded-xl size=xs color=indigo'
                            ).classes('bg-indigo-50 border border-indigo-100 font-bold')

                    ui.button('Create Custom Study Topic', icon='add', on_click=self.open_add_dialog)\
                        .props('outline rounded-xl color=indigo size=md').classes('font-bold min-h-[44px]')
            else:
                with ui.grid().classes('w-full grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-5'):
                    for task in self.tasks:
                        self.render_task_card(task)

    def render_task_card(self, task: Dict[str, Any]):
        task_id = task['id']
        deck = self.task_decks.get(task_id) or {}
        card_count = len(deck.get('cards') or [])
        quiz_obj = deck.get('quiz') if isinstance(deck.get('quiz'), dict) else None
        quiz_count = len((quiz_obj or {}).get('questions') or [])
        last_score = quiz_obj.get('last_score') if isinstance(quiz_obj, dict) else None
        has_any_material = card_count > 0 or quiz_count > 0

        mc_url = f'/planner/multiple-choice?{urlencode({"topic": task_id})}'
        fc_url = f'/planner/flashcards?{urlencode({"topic": task_id})}'

        def make_nav(dest: str):
            return lambda: ui.navigate.to(dest)

        def make_delete(tid: str, title: str, has_material: bool):
            def on_del():
                if not has_material:
                    asyncio.create_task(self.delete_task(tid))
                    return
                with ui.dialog() as dlg, ui.card().classes('libre-dialog-confirm w-full max-w-md p-5 rounded-2xl bg-white border border-slate-200 shadow-xl gap-3'):
                    ui.label(f'Delete "{title}"?').classes('text-base sm:text-lg font-bold text-slate-900 break-words')
                    ui.label('This will permanently remove this topic along with its saved flashcards and practice quiz.').classes('text-xs sm:text-sm text-slate-600')
                    with ui.row().classes('w-full justify-end gap-2 pt-2'):
                        ui.button('Cancel', on_click=dlg.close).props('flat rounded-xl color=grey-8').classes('min-h-[44px]')

                        def confirm_del():
                            dlg.close()
                            asyncio.create_task(self.delete_task(tid))

                        ui.button('Delete', on_click=confirm_del).props(
                            'unelevated rounded-xl color=negative data-testid="confirm-delete-topic-btn"'
                        ).classes('font-bold min-h-[44px]')
                dlg.open()
            return on_del

        with ui.card().classes(
            'p-5 rounded-2xl sm:rounded-3xl bg-white border border-slate-200/90 '
            'hover:shadow-md transition-shadow flex flex-col justify-between gap-4'
        ):
            with ui.column().classes('w-full gap-2'):
                with ui.row().classes('w-full justify-between items-start gap-2 flex-nowrap'):
                    with ui.column().classes('gap-0.5 flex-1 min-w-0'):
                        ui.label(task['title']).classes('text-base sm:text-lg font-bold text-slate-800 leading-snug break-words')
                        date_str = task.get('due_date') or 'No target date'
                        ui.label(f'Target: {date_str}').classes('text-xs text-slate-600 font-medium')

                    ui.button(icon='delete', on_click=make_delete(task_id, task['title'], has_any_material))\
                        .props(f'flat dense round color=grey size=sm aria-label="Delete topic and study materials" data-testid="topic-delete-btn-{task_id}"')\
                        .tooltip('Delete topic and study materials')

                if card_count > 0 or quiz_count > 0 or (isinstance(last_score, dict) and last_score.get('total')):
                    with ui.row().classes('items-center gap-1.5 flex-wrap pt-1'):
                        if quiz_count > 0:
                            ui.label(f'{quiz_count} Q&A {"question" if quiz_count == 1 else "questions"}').props(
                                f'data-testid="topic-quiz-badge-{task_id}"'
                            ).classes('text-xs font-semibold text-emerald-800 bg-emerald-50 border border-emerald-200/70 px-2 py-0.5 rounded-lg')
                        if card_count > 0:
                            ui.label(f'{card_count} {"flashcard" if card_count == 1 else "flashcards"}').props(
                                f'data-testid="topic-fc-badge-{task_id}"'
                            ).classes('text-xs font-semibold text-indigo-700 bg-indigo-50 border border-indigo-100 px-2 py-0.5 rounded-lg')
                        if isinstance(last_score, dict) and last_score.get('total'):
                            ui.label(
                                f"Last score: {last_score['correct']}/{last_score['total']} ({last_score.get('percent', 0)}%)"
                            ).props(f'data-testid="topic-score-badge-{task_id}"').classes(
                                'text-xs font-semibold text-slate-700 bg-slate-100 border border-slate-200 px-2 py-0.5 rounded-lg'
                            )

            with ui.column().classes('w-full gap-2 pt-2 border-t border-slate-100'):
                ui.button('Multiple Choice Q&A', icon='quiz', on_click=make_nav(mc_url)).props(
                    f'unelevated rounded-xl color=indigo size=md data-testid="topic-mc-btn-{task_id}"'
                ).classes('w-full font-bold min-h-[44px]')
                ui.button('Flashcard', icon='style', on_click=make_nav(fc_url)).props(
                    f'outline rounded-xl color=indigo size=md data-testid="topic-fc-btn-{task_id}"'
                ).classes('w-full font-bold min-h-[44px]')

    def open_add_dialog(self):
        with ui.dialog() as self.add_dialog, ui.card().classes('libre-dialog-confirm w-full max-w-md p-5 sm:p-6 rounded-3xl bg-white border border-slate-200 shadow-2xl'):
            ui.label('New Study Topic').classes('text-xl font-bold mb-4 text-slate-800')
            name = ui.input('Topic Name (e.g. Chapter 4 Data Modeling)').classes('w-full mb-3 text-sm').props('outlined rounded autofocus')
            date = ui.input('Target Date').props('outlined rounded type=date').classes('w-full mb-6 text-sm')
            with ui.row().classes('w-full justify-end gap-2 flex-wrap'):
                ui.button('Cancel', on_click=self.add_dialog.close).props('flat color=grey-8').classes('min-h-[44px]')
                ui.button('Create Topic', on_click=lambda: self.add_task(name.value, date.value)).props('unelevated rounded-xl color=indigo font-bold').classes('min-h-[44px]')
        self.add_dialog.open()

    def build_ui(self):
        self.client = ui.context.client
        drawer = sidebar()
        header(drawer_reference=drawer)
        with ui.column().classes('libre-page-shell max-w-[1600px] safe-pb-mobile-nav'):
            self.container = ui.column().classes('w-full')


async def planner_page():
    app.storage.client['page_path'] = '/planner'
    page = StudyPlannerPage()
    page.build_ui()
    await page.init()


async def planner_multiple_choice_page(topic_id: Optional[str] = None):
    app.storage.client['page_path'] = '/planner/multiple-choice'
    page = StudyModePage('quiz', topic_id=topic_id)
    page.build_ui()
    await page.init()


async def planner_flashcards_page(topic_id: Optional[str] = None):
    app.storage.client['page_path'] = '/planner/flashcards'
    page = StudyModePage('flashcards', topic_id=topic_id)
    page.build_ui()
    await page.init()
