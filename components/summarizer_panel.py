"""Modular UI panels for the upgraded Document Summarizer (stepper, outline, key-term chips)."""

from __future__ import annotations

from typing import Optional
from nicegui import ui

from core.services.extractive_summarizer import ExtractiveSummary


def render_progress_stepper(stage: int, status_text: str = '', is_ai_polished: bool = False) -> None:
    """Renders the 3-stage summarizer progress bar: Reading -> Finding key points -> Writing."""
    steps = [
        (1, 'menu_book', 'Reading'),
        (2, 'insights', 'Finding key points'),
        (3, 'auto_awesome', 'Writing' if is_ai_polished else 'Quick Summary'),
    ]
    with ui.column().classes('w-full gap-2 pb-3 mb-3 border-b border-slate-100'):
        with ui.row().classes('w-full items-center gap-2 flex-wrap'):
            for idx, icon_name, label in steps:
                done = stage > idx
                active = stage == idx
                if done:
                    pill_cls = 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    ic = 'check_circle'
                elif active:
                    pill_cls = 'bg-indigo-50 text-indigo-700 border-indigo-200'
                    ic = icon_name
                else:
                    pill_cls = 'bg-slate-50 text-slate-600 border-slate-200'
                    ic = icon_name
                with ui.row().classes(f'items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-bold {pill_cls}'):
                    ui.icon(ic, size='14px')
                    ui.label(f'{idx}. {label}')
                if idx < 3:
                    ui.icon('chevron_right', size='14px').classes('text-slate-600 hidden sm:inline')

        if status_text:
            ui.label(status_text).classes('text-xs font-medium text-slate-600')


def render_outline_and_terms(summary: ExtractiveSummary, book_id: Optional[str]) -> None:
    """Renders the chapter/section outline rail, key-term chips, and coverage metadata."""
    sp, ep = summary.pages_covered
    page_span = f'p. {sp}' if sp == ep else f'pp. {sp}–{ep}'
    ocr_note = f' · {summary.ocr_pages} OCR' if summary.ocr_pages else ''

    with ui.column().classes('w-full gap-3'):
        # Coverage & speed meta badge
        with ui.row().classes('w-full items-center gap-2 flex-wrap'):
            ui.label(
                f'{len(summary.sections)} section{"s" if len(summary.sections) != 1 else ""} · '
                f'{page_span} of {summary.total_pages}{ocr_note}'
            ).classes('text-xs font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 px-2.5 py-1 rounded-lg')
            ui.label(f'Extracted in {summary.elapsed_ms} ms').classes(
                'text-xs font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-lg'
            )

        # Chapter / Section Outline
        if summary.sections:
            with ui.column().classes('w-full gap-1.5'):
                ui.label('CHAPTER OUTLINE').classes('text-xs font-black text-slate-600 uppercase tracking-wider')
                with ui.row().classes('w-full gap-1.5 flex-wrap'):
                    for sec in summary.sections:
                        span = f'p. {sec.start_page}' if sec.start_page == sec.end_page else f'pp. {sec.start_page}–{sec.end_page}'
                        if book_id:
                            ui.button(
                                f'{sec.index}. {sec.title} ({span})',
                                on_click=lambda p=sec.start_page, bid=book_id: ui.navigate.to(f'/read/{bid}?page={p}'),
                            ).props('flat dense no-caps size=sm').classes(
                                'text-xs font-semibold text-slate-700 bg-slate-50 hover:bg-indigo-50 hover:text-indigo-700 '
                                'border border-slate-200 rounded-lg px-2.5 py-1 max-w-full truncate'
                            ).tooltip(f'Open Reader at page {sec.start_page}')
                        else:
                            ui.label(f'{sec.index}. {sec.title} ({span})').classes(
                                'text-xs font-semibold text-slate-700 bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1'
                            )

        # Key Terms Chips
        if summary.key_terms:
            with ui.column().classes('w-full gap-1.5'):
                ui.label('KEY TERMS').classes('text-xs font-black text-slate-600 uppercase tracking-wider')
                with ui.row().classes('w-full gap-1.5 flex-wrap'):
                    for item in summary.key_terms[:10]:
                        term = item['term']
                        defn = item['definition']
                        pg = item['page']
                        chip = ui.element('span').classes(
                            'text-xs font-semibold text-slate-800 bg-amber-50 border border-amber-200 '
                            'px-2.5 py-1 rounded-full cursor-help'
                        )
                        with chip:
                            ui.label(f'{term} · p.{pg}')
                            ui.tooltip(defn).classes('max-w-xs text-xs')
