"""Reusable status, error, topic-unavailable, and leave-confirmation panels for StudyModePage."""

from __future__ import annotations

from typing import Callable

from nicegui import ui


def render_topic_unavailable_panel() -> None:
    with ui.card().props('data-testid="topic-unavailable-panel"').classes(
        'w-full max-w-lg mx-auto p-6 sm:p-8 rounded-2xl bg-white border border-slate-200/90 '
        'shadow-sm text-center items-center gap-3'
    ):
        with ui.element('div').classes('p-3 rounded-full bg-slate-100'):
            ui.icon('lock_outline', size='2.5rem').classes('text-slate-600')
        ui.label('Topic unavailable').classes('text-lg sm:text-xl font-black text-slate-900')
        ui.label(
            'This study topic could not be opened. It may have been removed or is not available for your account.'
        ).classes('text-xs sm:text-sm text-slate-600 leading-relaxed')
        ui.button('Back to Study Planner', icon='arrow_back', on_click=lambda: ui.navigate.to('/planner')).props(
            'unelevated rounded-xl color=indigo size=md'
        ).classes('font-bold min-h-[44px] mt-2')


def open_leave_confirm_dialog(
    *,
    title: str,
    body: str,
    confirm_label: str,
    confirm_color: str,
    on_confirm: Callable[[], None],
) -> None:
    with ui.dialog() as dlg, ui.card().classes(
        'libre-dialog-confirm w-full max-w-md p-5 rounded-2xl bg-white border border-slate-200 shadow-xl gap-3'
    ):
        ui.label(title).classes('text-base sm:text-lg font-bold text-slate-900')
        ui.label(body).classes('text-xs sm:text-sm text-slate-600')
        with ui.row().classes('w-full justify-end gap-2 pt-2'):
            ui.button('Stay', on_click=dlg.close).props('flat rounded-xl color=grey-8').classes('min-h-[44px]')

            def confirm_and_close():
                on_confirm()
                dlg.close()
                ui.navigate.to('/planner')

            ui.button(confirm_label, on_click=confirm_and_close).props(
                f'unelevated rounded-xl color={confirm_color}'
            ).classes('font-bold min-h-[44px]')
    dlg.open()


def render_generation_error_panel(
    *,
    is_quiz: bool,
    message: str,
    can_retry: bool,
    has_saved: bool,
    on_choose_other: Callable[[], None],
    on_retry: Callable[[], None],
    on_open_saved: Callable[[], None],
) -> None:
    with ui.card().props('role="status" aria-live="polite" data-testid="generation-error-panel"').classes(
        'w-full max-w-lg mx-auto p-6 sm:p-8 rounded-2xl bg-white border border-rose-200 '
        'shadow-sm items-center text-center gap-3'
    ):
        with ui.element('div').classes('p-3 rounded-full bg-rose-50 border border-rose-100'):
            ui.icon('error_outline', size='2.5rem').classes('text-rose-600')
        ui.label('Could Not Create Multiple Choice Q&A' if is_quiz else 'Could Not Create Flashcards').classes(
            'text-lg font-bold text-slate-900'
        )
        ui.label(message).classes('text-xs sm:text-sm text-slate-700 leading-relaxed break-words')

        with ui.row().classes('items-center justify-center gap-2.5 flex-wrap pt-2'):
            ui.button('Choose another source', icon='refresh', on_click=on_choose_other).props(
                'unelevated rounded-xl color=indigo size=md data-testid="choose-another-source-btn"'
            ).classes('font-bold min-h-[44px]')
            if can_retry:
                ui.button('Retry', icon='replay', on_click=on_retry).props(
                    'outline rounded-xl color=indigo size=md data-testid="retry-generation-btn"'
                ).classes('font-bold min-h-[44px]')
            if has_saved:
                saved_label = 'Open saved quiz' if is_quiz else 'Open saved flashcards'
                ui.button(saved_label, icon='quiz' if is_quiz else 'style', on_click=on_open_saved).props(
                    'flat rounded-xl color=grey-8 size=md data-testid="open-saved-material-btn"'
                ).classes('font-semibold min-h-[44px]')
