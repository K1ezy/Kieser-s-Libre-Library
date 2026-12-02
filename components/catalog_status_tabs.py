"""Editorial segmented reading-status tab bar for the Catalog page."""

from __future__ import annotations

from typing import Callable, Sequence, Tuple

from nicegui import ui

# (tab_id, label, material_icon, active_icon_color_class)
STATUS_TAB_SPEC: Sequence[Tuple[str, str, str, str]] = (
    ('all', 'All Books', 'library_books', 'text-indigo-600'),
    ('favorites', 'Favorites', 'star', 'text-amber-500'),
    ('reading', 'Currently Reading', 'auto_stories', 'text-indigo-600'),
    ('want_to_read', 'Want to Read', 'bookmark', 'text-sky-600'),
    ('completed', 'Completed', 'check_circle', 'text-emerald-600'),
)


def render_catalog_status_tabs(
    container: ui.element,
    *,
    active_tab: str,
    counts: dict[str, int],
    on_select: Callable[[str], None],
) -> None:
    """Render a clean, accessible segmented tab rail for All Books / Favorites / Reading / Want / Completed."""
    container.clear()

    with container:
        with ui.row().props(
            'role="tablist" aria-label="Filter catalog by reading status" data-testid="catalog-status-tablist"'
        ).classes(
            'w-full items-center gap-1 p-1 rounded-2xl bg-slate-100/90 border border-slate-200/80 '
            'mobile-scroll-row flex-nowrap sm:flex-wrap overflow-x-auto no-scrollbar'
        ):
            for tab_id, label, icon_name, icon_accent in STATUS_TAB_SPEC:
                is_active = active_tab == tab_id
                count = int(counts.get(tab_id, 0))

                if is_active:
                    btn_cls = (
                        'bg-white text-slate-900 font-bold shadow-xs border border-slate-200/90 '
                        'rounded-xl'
                    )
                    icon_cls = icon_accent
                    badge_cls = 'bg-indigo-50 text-indigo-700 border border-indigo-100'
                else:
                    btn_cls = (
                        'bg-transparent text-slate-600 hover:text-slate-900 hover:bg-white/60 '
                        'font-medium border border-transparent rounded-xl'
                    )
                    icon_cls = 'text-slate-500'
                    badge_cls = 'bg-slate-200/70 text-slate-600 border border-transparent'

                def make_click(tid: str = tab_id):
                    return lambda: on_select(tid)

                with ui.button(on_click=make_click()).props(
                    f'flat no-caps dense role="tab" aria-selected="{"true" if is_active else "false"}" '
                    f'data-testid="catalog-tab-{tab_id}"'
                ).classes(
                    f'shrink-0 px-3 sm:px-3.5 py-1.5 min-h-[44px] sm:min-h-[38px] text-xs sm:text-sm '
                    f'transition-colors duration-150 cursor-pointer whitespace-nowrap {btn_cls}'
                ):
                    with ui.row().classes('items-center gap-1.5 flex-nowrap'):
                        ui.icon(icon_name, size='16px').classes(f'shrink-0 {icon_cls}')
                        ui.label(label).classes('leading-none whitespace-nowrap')
                        ui.label(str(count)).classes(
                            f'ml-0.5 px-2 py-0.5 rounded-full text-xs font-bold leading-none tabular-nums {badge_cls}'
                        )
