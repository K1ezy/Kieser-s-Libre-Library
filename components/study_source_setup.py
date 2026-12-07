"""Shared source-picker, count-configuration, and inline save-step UI for StudyModePage."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict

from nicegui import events, ui

from core.database.mongo_manager import mongo_db
from core.services.quiz_generation import validate_quiz_count

if TYPE_CHECKING:
    from ui.pages.planner_study_mode import StudyModePage


def suggest_topic_title(source_label: str) -> str:
    """Derive a clean editable topic title from a library book title or uploaded filename."""
    cleaned = re.sub(r'\s*\[[A-Z0-9]+\]\s*$', '', (source_label or '').strip())
    if '.' in cleaned and len(cleaned.rsplit('.', 1)[-1]) <= 5:
        cleaned = Path(cleaned).stem
    cleaned = re.sub(r'[_-]+', ' ', cleaned).strip()
    return cleaned[:80] if cleaned else 'New Study Topic'


def render_study_setup_view(page: "StudyModePage") -> None:
    """Render document-first source selection, count settings, and inline save step."""
    has_existing_saved = bool(page.active_topic and page._has_saved_for_mode(page.active_deck))

    with ui.column().classes('w-full max-w-3xl mx-auto gap-2 md:gap-4 pb-3 md:pb-6'):
        # 1. Source Picker Card(s)
        with ui.row().classes('w-full justify-center gap-2 md:gap-4 items-stretch flex-col md:flex-row'):
            with ui.card().classes('flex-1 flex flex-col justify-between p-2.5 sm:p-5 rounded-2xl bg-white border border-slate-200/90 shadow-xs'):
                with ui.column().classes('w-full gap-2'):
                    with ui.row().classes('items-center gap-2 mb-1'):
                        with ui.element('div').classes('p-2 rounded-xl bg-purple-50 border border-purple-100'):
                            ui.icon('library_books', size='sm').classes('text-purple-600')
                        with ui.column().classes('gap-0'):
                            ui.label('From Library').classes('font-bold text-slate-800 text-sm sm:text-base')
                            ui.label('Select an existing catalog document').classes('hidden sm:block text-xs text-slate-600')

                    page.library_select = ui.select(
                        page.library_options or {'loading': 'Loading library catalog...'},
                        label='Choose Document',
                        with_input=True,
                    ).props('outlined dense options-dense bg-color=white rounded data-testid="study-library-select"').classes(
                        'w-full md:mt-2 text-sm libre-field-target'
                    )

            with ui.card().classes('flex-1 flex flex-col justify-between p-2.5 sm:p-5 rounded-2xl bg-white border border-slate-200/90 shadow-xs'):
                with ui.column().classes('w-full gap-2'):
                    with ui.row().classes('items-center gap-2 mb-1'):
                        with ui.element('div').classes('p-2 rounded-xl bg-indigo-50 border border-indigo-100'):
                            ui.icon('cloud_upload', size='sm').classes('text-indigo-600')
                        with ui.column().classes('gap-0'):
                            ui.label('Upload File').classes('font-bold text-slate-800 text-sm sm:text-base')
                            ui.label('PDF, DOCX, PPTX, EPUB, TXT').classes('text-xs text-slate-600')

                    async def handle_stage_upload(e: events.UploadEventArguments):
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
                            page.safe_notify('Could not read uploaded file.', type='negative')
                            return
                        page.source_kind = 'upload'
                        page.source_payload = {'filename': fname, 'content': content_bytes}
                        page.source_label = fname
                        sync_setup()

                    ui.upload(
                        label='Drop file here or browse',
                        auto_upload=True,
                        on_upload=handle_stage_upload,
                        max_file_size=200_000_000,
                    ).props('color=indigo accept=.pdf,.txt,.docx,.pptx,.epub flat bordered rounded data-testid="study-upload-input"').classes(
                        'w-full rounded-xl libre-uploader'
                    )

        # Selected source banner + Change source button
        source_banner = ui.row().props('data-testid="study-selected-source"').classes(
            'w-full items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl '
            'bg-emerald-50 border border-emerald-200/80 flex-wrap'
        )
        with source_banner:
            source_text = ui.label('').classes('text-xs sm:text-sm font-semibold text-emerald-900 break-words flex-1 min-w-0')

            def clear_source():
                page.source_kind = None
                page.source_payload = None
                page.source_label = ''
                if page.library_select:
                    page.library_select.value = None
                    page.library_select.update()
                page.save_step_open = False
                save_step_container.set_visibility(False)
                sync_setup()

            ui.button('Change source', on_click=clear_source).props('flat dense rounded-lg color=grey-8 size=sm').classes('font-semibold')
        source_banner.set_visibility(False)

        # 2. Count configuration
        with ui.expansion('Question options' if page.is_quiz else 'Flashcard options', icon='tune').classes(
            'libre-disclosure w-full rounded-xl surface-card border border-slate-200'
        ).props('dense data-testid="study-count-options"'), ui.column().classes('w-full p-2 sm:p-4 gap-2'):
            if page.is_quiz:
                with ui.row().classes('w-full items-center justify-between gap-3 flex-wrap'):
                    with ui.column().classes('gap-0.5 min-w-0 flex-1'):
                        ui.label('Number of questions').classes('font-bold text-slate-800 text-sm')
                        ui.label('Enter a whole number from 1 to 30. Three choices per question.').classes('text-xs text-slate-600')
                    count_input = ui.input(
                        label='Number of questions', value=str(page.count_value)
                    ).props('outlined dense rounded bg-color=white inputmode="numeric" data-testid="quiz-count-input"').classes(
                        'w-44 text-sm font-semibold libre-field-target'
                    )
                count_error = ui.label('').props('role="alert" data-testid="quiz-count-error"').classes(
                    'text-xs font-semibold text-rose-700'
                )
                count_error.set_visibility(False)
                with ui.row().props('role="note" data-testid="quiz-count-caution"').classes(
                    'w-full items-start gap-2 p-3 rounded-xl bg-amber-50 border border-amber-200/80 mt-1 flex-nowrap'
                ):
                    ui.icon('info', size='xs').classes('text-amber-700 mt-0.5 shrink-0')
                    ui.label(
                        'Generates up to your requested number. Shorter, bullet-only, or diagram-heavy documents '
                        'may produce fewer questions because every item requires a unique concept and two distinct, '
                        'source-backed wrong choices.'
                    ).classes('text-xs text-amber-900 leading-relaxed break-words')
                qty_select = None
            else:
                with ui.row().classes('w-full items-center justify-between gap-3 flex-wrap'):
                    with ui.column().classes('gap-0.5 min-w-0 flex-1'):
                        ui.label('Flashcard Quantity').classes('font-bold text-slate-800 text-sm')
                        ui.label('The deck may be smaller if there are fewer usable facts.').classes('text-xs text-slate-600')
                    qty_select = ui.select(
                        options={
                            5: '5 Flashcards (Quick)',
                            10: '10 Flashcards (Standard)',
                            15: '15 Flashcards (Recommended)',
                            20: '20 Flashcards (In-depth)',
                            25: '25 Flashcards (Comprehensive)',
                            30: '30 Flashcards (Maximum)',
                        },
                        value=page.count_value if page.count_value in (5, 10, 15, 20, 25, 30) else 15,
                        label='Deck Size',
                    ).props('outlined dense options-dense bg-color=white rounded data-testid="fc-count-select"').classes(
                        'w-52 text-sm font-semibold'
                    )
                count_input = None
                count_error = None

        if page.active_topic:
            with ui.row().classes('w-full items-center gap-2 px-3.5 py-2 rounded-xl bg-indigo-50/70 border border-indigo-100'):
                ui.icon('folder', size='xs').classes('text-indigo-600 shrink-0')
                ui.label(f"Saving to topic: {page.active_topic['title']}").classes(
                    'text-xs sm:text-sm font-semibold text-indigo-900 break-words'
                )

        # Primary Generate Action Row
        with ui.row().classes('w-full items-center justify-end gap-3 flex-wrap pt-1'):
            if has_existing_saved:
                back_label = 'Back to saved quiz' if page.is_quiz else 'Back to saved flashcards'
                ui.button(back_label, icon='arrow_back', on_click=page._render_saved_study_view).props(
                    'flat rounded-xl color=grey-8 size=md'
                ).classes('font-semibold min-h-[44px]')

            primary_label = 'Generate questions' if page.is_quiz else 'Generate flashcards'
            primary_btn = ui.button(
                primary_label, icon='auto_awesome', on_click=lambda: on_primary_click()
            ).props('unelevated rounded-xl color=indigo size=md data-testid="study-primary-generate-btn"').classes(
                'font-bold px-6 min-h-[44px] shadow-sm'
            )
            primary_btn.disable()

        # 3. Inline Save Destination Step (only when entering without a topic)
        save_step_container = ui.card().props('data-testid="study-save-step"').classes(
            'w-full p-5 rounded-2xl bg-white border-2 border-indigo-200 shadow-sm flex flex-col gap-3'
        )
        save_step_container.set_visibility(False)

        save_state: Dict[str, Any] = {'choice': '__new__', 'new_title_input': None, 'save_error': None, 'confirm_btn': None}

        def build_save_step():
            save_step_container.clear()
            prefill = suggest_topic_title(page.source_label)
            with save_step_container:
                ui.label('Choose where to save').classes('text-base font-extrabold text-slate-900')
                if page.tasks:
                    options = {t['id']: t['title'] for t in page.tasks}
                    options['__new__'] = 'Create a new topic'
                    save_state['choice'] = page.tasks[0]['id']
                    dest_select = ui.select(
                        options=options, value=save_state['choice'], label='Destination topic'
                    ).props('outlined dense rounded bg-color=white data-testid="study-destination-select"').classes('w-full text-sm')
                else:
                    save_state['choice'] = '__new__'
                    dest_select = None
                    ui.label('Name a new topic to save your generated study material.').classes('text-xs text-slate-600')

                new_title_input = ui.input(
                    label='Topic title', value=prefill
                ).props('outlined dense rounded bg-color=white data-testid="study-new-topic-input"').classes('w-full text-sm')
                new_title_input.set_visibility(save_state['choice'] == '__new__')
                save_state['new_title_input'] = new_title_input

                if dest_select is not None:
                    def on_dest_change(e):
                        save_state['choice'] = e.value
                        new_title_input.set_visibility(e.value == '__new__')
                    dest_select.on_value_change(on_dest_change)

                save_err = ui.label('').props('role="alert" data-testid="study-save-error"').classes(
                    'text-xs font-semibold text-rose-700'
                )
                save_err.set_visibility(False)
                save_state['save_error'] = save_err

                with ui.row().classes('w-full justify-end gap-2 pt-1 flex-wrap'):
                    ui.button('Cancel', on_click=lambda: save_step_container.set_visibility(False)).props(
                        'flat rounded-xl color=grey-8'
                    ).classes('min-h-[44px]')

                    confirm_btn = ui.button(
                        'Generate and save',
                        icon='check',
                        on_click=lambda: asyncio.create_task(on_confirm_save_and_generate()),
                    ).props('unelevated rounded-xl color=indigo size=md data-testid="study-confirm-save-btn"').classes(
                        'font-bold px-5 min-h-[44px]'
                    )
                    save_state['confirm_btn'] = confirm_btn

        async def on_confirm_save_and_generate():
            if page._submitting or page.is_generating:
                return
            if not (page.source_kind and page.source_payload):
                if save_state['save_error']:
                    save_state['save_error'].text = 'Please choose a source document first.'
                    save_state['save_error'].set_visibility(True)
                return
            if page.is_quiz and not page.count_valid:
                if save_state['save_error']:
                    save_state['save_error'].text = 'Please enter a whole number from 1 to 30.'
                    save_state['save_error'].set_visibility(True)
                return

            choice = save_state['choice']
            if choice == '__new__':
                title_val = (save_state['new_title_input'].value if save_state['new_title_input'] else '').strip()
                if not title_val:
                    if save_state['save_error']:
                        save_state['save_error'].text = 'Please enter a topic title.'
                        save_state['save_error'].set_visibility(True)
                    return

            page._submitting = True
            if save_state['confirm_btn']:
                save_state['confirm_btn'].disable()
            if save_state['save_error']:
                save_state['save_error'].set_visibility(False)

            try:
                if choice == '__new__':
                    title_val = save_state['new_title_input'].value.strip()
                    created = await mongo_db.add_task(title=title_val, user_id=page.user_id)
                    if not created:
                        page._submitting = False
                        if save_state['confirm_btn']:
                            save_state['confirm_btn'].enable()
                        if save_state['save_error']:
                            save_state['save_error'].text = 'Could not create topic. Please try again.'
                            save_state['save_error'].set_visibility(True)
                        return
                    page.active_topic = created
                    page.tasks.insert(0, created)
                else:
                    found = next((t for t in page.tasks if t.get('id') == choice), None)
                    if not found:
                        page._submitting = False
                        if save_state['confirm_btn']:
                            save_state['confirm_btn'].enable()
                        return
                    page.active_topic = found
                    page.active_deck = page.task_decks.get(found['id'])

                page._render_header_meta()
                await page._start_generation()
            except Exception as ex:
                page._submitting = False
                if save_state['confirm_btn']:
                    save_state['confirm_btn'].enable()
                if save_state['save_error']:
                    save_state['save_error'].text = f'Could not start generation: {ex}'
                    save_state['save_error'].set_visibility(True)

        def on_primary_click():
            if page._submitting or page.is_generating or not (page.source_kind and page.source_payload):
                return
            if page.is_quiz and not page.count_valid:
                return
            if page.active_topic:
                page._submitting = True
                primary_btn.disable()
                asyncio.create_task(page._start_generation())
            else:
                page.save_step_open = True
                build_save_step()
                save_step_container.set_visibility(True)

        def sync_setup():
            if page.is_quiz and count_input is not None and count_error is not None:
                try:
                    page.count_value = validate_quiz_count(count_input.value)
                    page.count_valid = True
                    count_error.text = ''
                    count_error.set_visibility(False)
                except ValueError as err:
                    page.count_valid = False
                    count_error.text = str(err)
                    count_error.set_visibility(True)
            elif not page.is_quiz and qty_select is not None:
                page.count_valid = True
                try:
                    page.count_value = min(30, max(1, int(qty_select.value or 15)))
                except Exception:
                    page.count_value = 15

            has_source = bool(page.source_kind and page.source_payload)
            if has_source:
                prefix = 'Uploaded file' if page.source_kind == 'upload' else 'Library document'
                source_text.text = f'Ready ({prefix}): {page.source_label}'
                source_banner.set_visibility(True)
            else:
                source_banner.set_visibility(False)

            if has_source and page.count_valid and not page.is_generating:
                primary_btn.enable()
            else:
                primary_btn.disable()

        def on_library_change(e):
            val = e.value if hasattr(e, 'value') else (page.library_select.value if page.library_select else None)
            if val and str(val) not in ('loading', 'none', 'error', ''):
                page.source_kind = 'library'
                page.source_payload = str(val)
                page.source_label = page.library_options.get(str(val), 'Selected Document')
            elif page.source_kind == 'library':
                page.source_kind = None
                page.source_payload = None
                page.source_label = ''
            sync_setup()

        page.library_select.on_value_change(on_library_change)
        if page.is_quiz and count_input is not None:
            count_input.on_value_change(lambda _e: sync_setup())
        elif qty_select is not None:
            qty_select.on_value_change(lambda _e: sync_setup())
        sync_setup()
