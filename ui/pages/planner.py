"""Study Planner hub (/planner) and route entry points for dedicated study pages."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from nicegui import app, events, ui

from components.flashcard_carousel import FlashcardCarousel  # noqa: F401
from components.header import header
from components.sidebar import sidebar
from components.study_source_setup import suggest_topic_title as _suggest_topic_title  # noqa: F401
from core.database.mongo_manager import mongo_db
from core.services.planner_service import planner_service
from ui.pages.planner_study_mode import StudyModePage, stage_topic_upload


_EMPTY_DATE_SENTINELS = {'', 'no date', 'no target date', 'none', 'null'}


def _format_target_date(raw_date: Any) -> Optional[str]:
    """Return a clean target date string, or None when unset."""
    text = str(raw_date or '').strip()
    if text.lower() in _EMPTY_DATE_SENTINELS:
        return None
    return text


class StudyPlannerPage:
    """Topic-first Study Planner hub with unified creation and compact mobile-first cards."""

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
                    ui.label('Error loading planner tasks. Please refresh.').classes('text-rose-700 font-semibold')

    async def add_task(
        self,
        title: str,
        date: str = '',
        *,
        source_kind: Optional[str] = None,
        library_book_id: Optional[str] = None,
        library_book_title: Optional[str] = None,
        upload_payload: Optional[Dict[str, Any]] = None,
        launch_mode: str = 'stay',
    ):
        clean_title = (title or '').strip()
        if not clean_title:
            self.safe_notify('Topic name cannot be empty.', type='warning')
            return
        try:
            uid = app.storage.user.get('user_id')
            if not uid:
                self.safe_notify('Authentication required.', type='warning')
                return
            created = await mongo_db.add_task(
                title=clean_title,
                due_date=(date or '').strip(),
                user_id=uid,
                linked_book_id=library_book_id if source_kind == 'library' else None,
                linked_book_title=library_book_title if source_kind == 'library' else None,
            )
            if self.add_dialog:
                self.add_dialog.close()
            if not created or not created.get('id'):
                self.safe_notify('Could not add topic.', type='negative')
                return

            new_id = str(created['id'])
            if source_kind == 'library' and library_book_id and launch_mode in ('quiz', 'flashcards'):
                app.storage.user['planner_book_id'] = str(library_book_id)
                route = '/planner/multiple-choice' if launch_mode == 'quiz' else '/planner/flashcards'
                ui.navigate.to(f'{route}?{urlencode({"topic": new_id})}')
                return

            if source_kind == 'upload' and upload_payload and launch_mode in ('quiz', 'flashcards'):
                stage_topic_upload(
                    new_id,
                    str(upload_payload.get('filename') or 'uploaded_document.txt'),
                    upload_payload['content'],
                )
                route = '/planner/multiple-choice' if launch_mode == 'quiz' else '/planner/flashcards'
                ui.navigate.to(f'{route}?{urlencode({"topic": new_id})}')
                return

            self.safe_notify('Topic added successfully!', type='positive')
            await self.init()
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
            # 1. Clean Single-Action Header Bar
            with ui.row().classes('w-full justify-between items-center mb-3 md:mb-5 flex-nowrap gap-2 libre-planner-heading'):
                with ui.column().classes('gap-0.5 min-w-0'):
                    ui.element('h1').classes(
                        'text-2xl sm:text-3xl font-black text-slate-900 tracking-tight m-0 leading-tight'
                    )._props['innerHTML'] = 'Study Planner'
                    ui.label('Organize topics and practice with Q&A quizzes or flashcards.').classes(
                        'hidden md:block text-sm text-slate-600'
                    )

                ui.button('New Topic', icon='add', on_click=self.open_add_dialog)\
                    .props('unelevated rounded-xl color=primary size=md no-caps data-testid="planner-new-topic-btn"')\
                    .classes('font-bold min-h-[44px] px-4 shrink-0')

            # 2. Topic List Header
            with ui.row().classes('w-full justify-between items-center mb-2.5 gap-2 flex-wrap'):
                ui.label('Your Study Topics').classes('text-sm sm:text-base font-extrabold text-slate-800')
                if self.tasks:
                    ui.label(f'{len(self.tasks)} {"topic" if len(self.tasks) == 1 else "topics"}').classes(
                        'text-xs font-semibold text-slate-600'
                    )

            # 3. Minimal Empty State OR Compact Responsive Topic Grid
            if not self.tasks:
                with ui.column().props('data-testid="planner-empty-state"').classes(
                    'w-full items-center py-8 sm:py-12 px-5 text-center surface-card border border-dashed '
                    'border-slate-300 rounded-2xl shadow-xs gap-2.5'
                ):
                    with ui.element('div').classes(
                        'w-12 h-12 rounded-2xl bg-indigo-50 border border-indigo-100 flex items-center justify-center'
                    ):
                        ui.icon('auto_stories', size='24px').classes('text-indigo-600')
                    ui.label('No study topics yet').classes('text-slate-900 text-base sm:text-lg font-bold')
                    ui.label(
                        'Add a topic to generate Multiple Choice Q&A quizzes and Flashcards from your documents.'
                    ).classes('text-slate-600 text-xs sm:text-sm max-w-md')
                    ui.button('New Topic', icon='add', on_click=self.open_add_dialog)\
                        .props('unelevated rounded-xl color=primary size=md no-caps data-testid="planner-empty-new-topic-btn"')\
                        .classes('font-bold min-h-[44px] px-5 mt-1')
            else:
                with ui.grid().classes('w-full grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 sm:gap-4'):
                    for task in self.tasks:
                        self.render_task_card(task)

    def render_task_card(self, task: Dict[str, Any]):
        task_id = task['id']
        deck = self.task_decks.get(task_id) or {}
        card_count = len(deck.get('cards') or [])
        quiz_obj = deck.get('quiz') if isinstance(deck.get('quiz'), dict) else None
        quiz_count = len((quiz_obj or {}).get('questions') or [])
        last_score = quiz_obj.get('last_score') if isinstance(quiz_obj, dict) else None
        has_quiz = quiz_count > 0
        has_cards = card_count > 0
        has_any_material = has_quiz or has_cards
        target_date = _format_target_date(task.get('due_date'))

        mc_url = f'/planner/multiple-choice?{urlencode({"topic": task_id})}'
        fc_url = f'/planner/flashcards?{urlencode({"topic": task_id})}'

        def make_nav(dest: str):
            return lambda: ui.navigate.to(dest)

        def make_delete(tid: str, title: str, has_material: bool):
            def on_del():
                body_text = (
                    'This will permanently remove this topic along with its saved flashcards and practice quiz.'
                    if has_material
                    else 'This will permanently remove this study topic.'
                )
                with ui.dialog() as dlg, ui.card().classes(
                    'libre-dialog-confirm w-[calc(100vw-2rem)] max-w-md p-5 rounded-2xl bg-white border border-slate-200 shadow-xl gap-3'
                ):
                    ui.label(f'Delete "{title}"?').classes('text-base sm:text-lg font-bold text-slate-900 break-words')
                    ui.label(body_text).classes('text-xs sm:text-sm text-slate-600')
                    with ui.row().classes('w-full justify-end gap-2 pt-1'):
                        ui.button('Cancel', on_click=dlg.close).props('flat rounded-xl color=grey-8 no-caps').classes('min-h-[44px]')

                        def confirm_del():
                            dlg.close()
                            asyncio.create_task(self.delete_task(tid))

                        ui.button('Delete', on_click=confirm_del).props(
                            'unelevated rounded-xl color=negative no-caps data-testid="confirm-delete-topic-btn"'
                        ).classes('font-bold min-h-[44px]')
                dlg.open()
            return on_del

        with ui.card().props(f'data-testid="topic-card-{task_id}"').classes(
            'libre-topic-card p-3 sm:p-4 rounded-2xl surface-card border border-slate-200/90 '
            'hover:border-indigo-300 hover:shadow-sm transition-all flex flex-col justify-between gap-2.5'
        ):
            # Row 1: Header (2-line clamped title + accessible 44x44 delete button)
            with ui.column().classes('w-full gap-1.5'):
                with ui.row().classes('w-full justify-between items-start gap-1 flex-nowrap'):
                    ui.label(task['title']).classes(
                        'text-sm sm:text-base font-bold text-slate-900 leading-snug line-clamp-2 break-words flex-1 min-w-0 pt-0.5'
                    )
                    ui.button(icon='delete_outline', on_click=make_delete(task_id, task['title'], has_any_material))\
                        .props(f'flat dense round color=grey-7 size=sm aria-label="Delete topic" data-testid="topic-delete-btn-{task_id}"')\
                        .classes('min-w-[44px] min-h-[44px] -mt-2 -mr-2 shrink-0')\
                        .tooltip('Delete topic')

                # Row 2: Compact Inline Metadata Strip
                with ui.row().classes('w-full items-center gap-1.5 flex-wrap'):
                    if target_date:
                        with ui.row().props(f'data-testid="topic-date-badge-{task_id}"').classes(
                            'items-center gap-1 text-xs font-medium text-slate-600 bg-slate-100/90 border border-slate-200/80 px-2 py-0.5 rounded-lg'
                        ):
                            ui.icon('event', size='13px').props('aria-hidden=true').classes('text-slate-600')
                            ui.label(target_date).classes('text-xs font-medium text-slate-700')
                    if has_quiz:
                        ui.label(f'{quiz_count} Q&A').props(
                            f'data-testid="topic-quiz-badge-{task_id}"'
                        ).classes('text-xs font-semibold text-emerald-800 bg-emerald-50 border border-emerald-200/70 px-2 py-0.5 rounded-lg')
                    if isinstance(last_score, dict) and last_score.get('total'):
                        ui.label(f"Last: {last_score.get('percent', 0)}%").props(
                            f'data-testid="topic-score-badge-{task_id}"'
                        ).classes('text-xs font-semibold text-slate-700 bg-slate-100 border border-slate-200 px-2 py-0.5 rounded-lg')
                    if has_cards:
                        ui.label(f'{card_count} {"Card" if card_count == 1 else "Cards"}').props(
                            f'data-testid="topic-fc-badge-{task_id}"'
                        ).classes('text-xs font-semibold text-indigo-700 bg-indigo-50 border border-indigo-100 px-2 py-0.5 rounded-lg')
                    if not has_any_material:
                        ui.label('No study sets yet').props(
                            f'data-testid="topic-empty-meta-{task_id}"'
                        ).classes('text-xs font-medium text-slate-600')

            # Row 3: Compact Side-by-Side State-Aware Action Bar
            with ui.grid(columns=2).classes('w-full gap-2 pt-2 border-t border-slate-100'):
                if has_quiz:
                    ui.button('Q&A', icon='quiz', on_click=make_nav(mc_url)).props(
                        f'unelevated rounded-xl color=indigo size=sm no-caps data-has-material="true" data-testid="topic-mc-btn-{task_id}"'
                    ).classes('w-full font-bold min-h-[38px] text-xs sm:text-sm')
                else:
                    ui.button('+ Q&A', on_click=make_nav(mc_url), color=None).props(
                        f'flat rounded-xl size=sm no-caps data-has-material="false" data-testid="topic-mc-btn-{task_id}"'
                    ).classes('w-full font-semibold min-h-[38px] text-xs sm:text-sm libre-topic-action-empty')

                if has_cards:
                    ui.button('Flashcards', icon='style', on_click=make_nav(fc_url), color=None).props(
                        f'flat rounded-xl size=sm no-caps data-has-material="true" data-testid="topic-fc-btn-{task_id}"'
                    ).classes('w-full font-bold min-h-[38px] text-xs sm:text-sm libre-topic-action-ready')
                else:
                    ui.button('+ Flashcards', on_click=make_nav(fc_url), color=None).props(
                        f'flat rounded-xl size=sm no-caps data-has-material="false" data-testid="topic-fc-btn-{task_id}"'
                    ).classes('w-full font-semibold min-h-[38px] text-xs sm:text-sm libre-topic-action-empty')

    def open_add_dialog(self):
        state: Dict[str, Any] = {
            'source_tab': 'library',
            'source_kind': None,
            'book_id': None,
            'book_title': '',
            'upload_payload': None,
            'launch_mode': 'stay',
            'library_loaded': False,
            'library_options': {},
        }

        with ui.dialog() as self.add_dialog, ui.card().classes(
            'libre-dialog-confirm w-[calc(100vw-2rem)] max-w-md p-4 sm:p-5 rounded-3xl bg-white border border-slate-200 shadow-2xl gap-3'
        ):
            with ui.row().classes('w-full items-center justify-between gap-2'):
                ui.label('New Study Topic').classes('text-lg sm:text-xl font-bold text-slate-900')
                ui.button(icon='close', on_click=self.add_dialog.close).props(
                    'flat round dense color=grey-7 aria-label="Close new topic dialog"'
                ).classes('min-w-[44px] min-h-[44px]')

            name_input = ui.input('Topic Name (e.g. Chapter 4 Data Modeling)').classes('w-full text-sm').props(
                'outlined dense rounded autofocus data-testid="new-topic-name-input"'
            )
            date_input = ui.input('Target Date (optional)').props(
                'outlined dense rounded type=date data-testid="new-topic-date-input"'
            ).classes('w-full text-sm')

            # Optional source attachment (collapsed by default so empty-topic creation stays compact)
            with ui.expansion('Attach a document now (optional)', icon='attach_file').props(
                'dense data-testid="new-topic-source-toggle"'
            ).classes('w-full rounded-xl border border-slate-200 bg-slate-50/70') as src_exp:
                with ui.column().classes('w-full p-2.5 gap-2.5'):
                    source_toggle = ui.toggle(
                        {'library': 'From Library', 'upload': 'Upload File'},
                        value='library',
                    ).props('dense no-caps unelevated rounded color=indigo toggle-color=indigo').classes('w-full')

                    lib_box = ui.column().classes('w-full gap-1.5')
                    with lib_box:
                        lib_select = ui.select(
                            {'loading': 'Loading library catalog...'},
                            label='Choose Library Document',
                            with_input=True,
                        ).props('outlined dense options-dense bg-color=white rounded data-testid="new-topic-library-select"').classes('w-full text-sm')

                    upload_box = ui.column().classes('w-full gap-1.5')
                    upload_box.set_visibility(False)
                    with upload_box:
                        async def handle_modal_upload(e: events.UploadEventArguments):
                            upload_file: Any = getattr(e, 'file', e)
                            fname = getattr(upload_file, 'name', None) or 'uploaded_document.txt'
                            content_bytes = None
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
                            if not content_bytes:
                                self.safe_notify('Could not read uploaded file.', type='negative')
                                return
                            state['source_kind'] = 'upload'
                            state['upload_payload'] = {'filename': fname, 'content': content_bytes}
                            state['book_id'] = None
                            state['book_title'] = ''
                            if not (name_input.value or '').strip():
                                name_input.value = _suggest_topic_title(fname)
                            if state['launch_mode'] == 'stay':
                                state['launch_mode'] = 'quiz'
                                mode_select.value = 'quiz'
                            attached_lbl.text = f'Attached file: {fname}'
                            attached_row.set_visibility(True)
                            mode_select.set_visibility(True)

                        ui.upload(
                            label='PDF, DOCX, PPTX, EPUB, TXT',
                            auto_upload=True,
                            on_upload=handle_modal_upload,
                            max_file_size=200_000_000,
                        ).props('color=indigo accept=.pdf,.txt,.docx,.pptx,.epub flat bordered rounded data-testid="new-topic-upload-input"').classes('w-full rounded-xl')

                    attached_row = ui.row().classes('w-full items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-emerald-50 border border-emerald-200/80')
                    with attached_row:
                        attached_lbl = ui.label('').classes('text-xs font-semibold text-emerald-900 truncate flex-1 min-w-0')

                        def clear_attachment():
                            state['source_kind'] = None
                            state['book_id'] = None
                            state['book_title'] = ''
                            state['upload_payload'] = None
                            state['launch_mode'] = 'stay'
                            lib_select.value = None
                            lib_select.update()
                            mode_select.value = 'stay'
                            mode_select.set_visibility(False)
                            attached_row.set_visibility(False)

                        ui.button(icon='close', on_click=clear_attachment).props('flat dense round color=grey-8 size=xs aria-label="Remove attached document"')
                    attached_row.set_visibility(False)

                    mode_select = ui.select(
                        {
                            'quiz': 'Generate Multiple Choice Q&A next',
                            'flashcards': 'Generate Flashcards next',
                            'stay': 'Just save empty topic',
                        },
                        value='stay',
                        label='After creating topic',
                    ).props('outlined dense rounded bg-color=white data-testid="new-topic-mode-select"').classes('w-full text-sm')
                    mode_select.set_visibility(False)

                    def on_mode_change(e):
                        state['launch_mode'] = str(e.value or 'stay')

                    mode_select.on_value_change(on_mode_change)

                    def on_tab_change(e):
                        state['source_tab'] = str(e.value or 'library')
                        lib_box.set_visibility(state['source_tab'] == 'library')
                        upload_box.set_visibility(state['source_tab'] == 'upload')

                    source_toggle.on_value_change(on_tab_change)

                    def on_lib_pick(e):
                        val = e.value
                        if val and str(val) not in ('loading', 'none', ''):
                            state['source_kind'] = 'library'
                            state['book_id'] = str(val)
                            state['book_title'] = state['library_options'].get(str(val), 'Selected Document')
                            state['upload_payload'] = None
                            if not (name_input.value or '').strip():
                                name_input.value = _suggest_topic_title(state['book_title'])
                            if state['launch_mode'] == 'stay':
                                state['launch_mode'] = 'quiz'
                                mode_select.value = 'quiz'
                            attached_lbl.text = f'Attached: {state["book_title"]}'
                            attached_row.set_visibility(True)
                            mode_select.set_visibility(True)
                        elif state['source_kind'] == 'library':
                            clear_attachment()

                    lib_select.on_value_change(on_lib_pick)

                    async def load_library_books():
                        if state['library_loaded']:
                            return
                        state['library_loaded'] = True
                        try:
                            all_books = await mongo_db.get_all_books(limit=500)
                            opts: Dict[str, str] = {}
                            for b in all_books:
                                b_id = b.get('id') or (str(b.get('_id')) if b.get('_id') else None)
                                if not b_id:
                                    continue
                                b_title = (b.get('title') or 'Untitled Document').strip()
                                ftype = (b.get('file_type') or '').upper()
                                opts[str(b_id)] = f'{b_title} [{ftype}]' if ftype else b_title
                            sorted_opts = dict(sorted(opts.items(), key=lambda item: item[1].lower()))
                            state['library_options'] = sorted_opts
                            if sorted_opts:
                                lib_select.options = sorted_opts
                            else:
                                lib_select.options = {'none': 'No library documents found'}
                                lib_select.disable()
                            lib_select.update()
                        except Exception:
                            lib_select.options = {'none': 'Library unavailable'}
                            lib_select.update()

                    src_exp.on_value_change(lambda e: asyncio.create_task(load_library_books()) if e.value else None)

            async def on_create_submit():
                await self.add_task(
                    name_input.value,
                    date_input.value,
                    source_kind=state['source_kind'],
                    library_book_id=state['book_id'],
                    library_book_title=state['book_title'],
                    upload_payload=state['upload_payload'],
                    launch_mode=state['launch_mode'],
                )

            name_input.on('keydown.enter', on_create_submit)

            with ui.row().classes('w-full justify-end gap-2 pt-1 flex-wrap'):
                ui.button('Cancel', on_click=self.add_dialog.close).props('flat rounded-xl color=grey-8 no-caps').classes('min-h-[44px]')
                ui.button('Create Topic', on_click=on_create_submit).props(
                    'unelevated rounded-xl color=indigo no-caps data-testid="confirm-create-topic-btn"'
                ).classes('font-bold min-h-[44px] px-5')
        self.add_dialog.open()

    def _render_loading_skeleton(self):
        with self.container:
            with ui.row().classes('w-full justify-between items-center mb-4'):
                ui.skeleton(width='180px', height='32px').classes('rounded-xl')
                ui.skeleton(width='120px', height='44px').classes('rounded-xl')
            with ui.grid().classes('w-full grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3'):
                for _ in range(3):
                    ui.skeleton(width='100%', height='128px').classes('rounded-2xl')

    def build_ui(self):
        self.client = ui.context.client
        drawer = sidebar()
        header(drawer_reference=drawer)
        with ui.column().classes('libre-page-shell max-w-[1600px]'):
            self.container = ui.column().classes('w-full')
            self._render_loading_skeleton()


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
