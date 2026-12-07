"""Unified Book Requisitions (Students, Faculty, Librarians, Admins)."""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any, Dict

from nicegui import app, ui

from components.header import header
from components.requisition_dialogs import (
    FORMAT_OPTIONS,
    open_book_request_dialog,
    open_staff_review_dialog,
)
from components.sidebar import sidebar
from core.auth.jwt_handler import get_current_user_role
from core.database.mongo_manager import mongo_db
from core.database.repositories.requisition_repository import RequisitionRepository

STATUS_BADGES = {
    "Pending Review": ("bg-amber-50 text-amber-700 border-amber-200", "hourglass_empty"),
    "Approved": ("bg-blue-50 text-blue-700 border-blue-200", "verified"),
    "In Procurement": ("bg-purple-50 text-purple-700 border-purple-200", "shopping_cart"),
    "Available in Library": ("bg-emerald-50 text-emerald-700 border-emerald-200", "check_circle"),
    "Declined": ("bg-rose-50 text-rose-700 border-rose-200", "cancel"),
}

FORMAT_BADGES = {
    "Online / Digital": ("bg-sky-50 text-sky-700 border-sky-200", "cloud_download"),
    "Physical Copy": ("bg-amber-50 text-amber-800 border-amber-200", "menu_book"),
    "Either": ("bg-slate-100 text-slate-700 border-slate-200", "auto_stories"),
}


async def requisitions_page(scope: str = '', status: str = ''):
    """
    Role-adaptive Book Requests (Students) & Curriculum Requisitions (Faculty / FM-LIBS-002).
    """
    app.storage.client['page_path'] = '/requisitions'

    drawer = sidebar()
    header(drawer_reference=drawer)

    user_id = str(app.storage.user.get('user_id') or 'guest')
    user_name = app.storage.user.get('name') or app.storage.user.get('username') or 'Library Member'
    user_role = get_current_user_role()
    is_student = user_role == 'student'
    can_manage = user_role in ('librarian', 'admin')
    can_export = user_role in ('faculty', 'librarian', 'admin')

    user_profile = await mongo_db.get_user_profile(user_id) or {}
    user_email = user_profile.get('email') or f"{(app.storage.user.get('username') or 'user').lower()}@nemsu.edu.ph"
    user_department = user_profile.get('program') or 'BSCS'

    # Pre-loaded catalog map for Librarian fulfillment linking
    catalog_books: Dict[str, str] = {}
    if can_manage:
        raw_books = await mongo_db.get_all_books(limit=500, projection={"_id": 0, "id": 1, "title": 1})
        for b in raw_books:
            bid = b.get('id')
            if bid:
                catalog_books[str(bid)] = b.get('title', 'Untitled')

    # Filter state
    initial_status = status if status in STATUS_BADGES else 'All'
    filters: Dict[str, str] = {
        'status': initial_status,
        'scope': 'mine' if scope == 'mine' else 'all',
        'format': 'All',     # All | Online / Digital | Physical Copy | Either
        'sort': 'upvotes' if can_manage else 'newest',
    }

    prefill_title = ''
    try:
        prefill_title = str(app.storage.user.pop('request_book_title', '') or '').strip()
    except Exception:
        prefill_title = ''

    with ui.column().classes('libre-page-shell w-full max-w-[1600px] mx-auto'):
        # 1. Header Banner
        with ui.row().classes('w-full items-center justify-between gap-2 sm:gap-4 sm:mb-5 flex-wrap'):
            with ui.row().classes('items-center gap-3 min-w-0'):
                with ui.element('div').classes('p-2.5 rounded-2xl bg-indigo-50 text-indigo-600 border border-indigo-100 shadow-sm shrink-0'):
                    ui.icon('post_add', size='28px')
                with ui.column().classes('gap-0 min-w-0'):
                    ui.label(
                        'Book Requests' if is_student else 'Book Requests & Requisitions Portal'
                    ).classes('text-2xl sm:text-3xl font-black text-slate-900 tracking-tight')
                    ui.label(
                        'Request online e-books or physical copies — or upvote books other students want.'
                        if is_student
                        else 'Unified student book requests & faculty curriculum requisitions (NEMSU Tandag Campus).'
                    ).classes('hidden sm:block text-sm text-slate-600')

            with ui.row().classes('items-center gap-2.5 flex-wrap'):
                quota_badge = ui.label('').classes(
                    'text-xs font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 px-3 py-1.5 rounded-full'
                )
                quota_badge.set_visibility(is_student)

                def trigger_new_request(initial_title: str = ''):
                    open_book_request_dialog(
                        user_id=user_id,
                        user_name=user_name,
                        user_email=user_email,
                        user_role=user_role,
                        user_department=user_department,
                        on_submitted=refresh_all,
                        prefill_title=initial_title,
                    )

                if can_manage:
                    queue_target = '#request-results' if initial_status == 'Pending Review' else '/requisitions?status=Pending%20Review'
                    ui.link('Review pending requests', queue_target).classes(
                        'inline-flex min-h-[44px] items-center rounded-xl bg-indigo-600 px-3 text-sm font-bold text-white no-underline'
                    )

                ui.button(
                    'Request a Book' if is_student else 'Submit Book Requisition',
                    icon='add',
                    on_click=lambda: trigger_new_request(''),
                ).props(
                    ('flat' if can_manage else 'unelevated') +
                    ' rounded-xl color=indigo no-caps data-testid="new-book-request-btn"'
                ).classes(
                    'min-h-[44px] font-bold px-3'
                )

        # 2. Status Summary Metrics
        summary_container = ui.row().classes('w-full grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-4 sm:mb-5')

        async def refresh_summary():
            summary_container.clear()
            counts = await mongo_db.get_requisition_status_counts()
            total_reqs = sum(counts.values())
            if is_student:
                pending_mine = await mongo_db.count_user_pending_requisitions(user_id)
                quota_badge.set_text(
                    f'{pending_mine} / {RequisitionRepository.STUDENT_PENDING_LIMIT} Pending Requests'
                )

            with summary_container:
                metric_cards = [
                    ("receipt", "Total Requests", str(total_reqs), "text-slate-700", "bg-slate-100"),
                    ("pending_actions", "Pending Review", str(counts.get("Pending Review", 0)), "text-amber-600", "bg-amber-50"),
                    ("local_shipping", "In Procurement", str(counts.get("In Procurement", 0)), "text-purple-600", "bg-purple-50"),
                    ("library_add_check", "Available Now", str(counts.get("Available in Library", 0)), "text-emerald-600", "bg-emerald-50"),
                ]
                for icon_name, label_text, val_text, text_col, bg_col in metric_cards:
                    with ui.card().classes('p-3.5 sm:p-4 rounded-2xl bg-white border border-slate-200 shadow-sm'):
                        with ui.row().classes('items-center gap-2 mb-1'):
                            with ui.element('div').classes(f'p-1.5 rounded-xl {bg_col} {text_col}'):
                                ui.icon(icon_name, size='18px')
                            ui.label(label_text).classes('text-xs font-bold text-slate-600 uppercase tracking-wider')
                        ui.label(val_text).classes('text-xl sm:text-2xl font-black text-slate-900')

        # 3. Filters & Controls Bar
        with ui.column().classes('w-full gap-2 sm:gap-3 sm:mb-5'):
            # Status tabs + Staff CSV Export
            with ui.row().classes('w-full items-center justify-between gap-3 flex-wrap'):
                with ui.row().classes('gap-2 bg-slate-100 p-1 rounded-2xl flex-nowrap overflow-x-auto mobile-scroll-row max-w-full'):
                    status_tabs = ["All", "Pending Review", "Approved", "In Procurement", "Available in Library", "Declined"]
                    tab_btns: Dict[str, Any] = {}
                    for st in status_tabs:
                        def make_tab_click(selected=st):
                            async def on_click():
                                filters['status'] = selected
                                for k, b in tab_btns.items():
                                    if k == selected:
                                        b.props('unelevated color=white text-color=indigo')
                                    else:
                                        b.props('flat color=grey-7')
                                await load_requisitions_list()
                            return on_click

                        tab_btns[st] = ui.button(st, on_click=make_tab_click(st)).props(
                            'rounded-xl size=sm no-caps '
                            + ('unelevated color=white text-color=indigo' if st == initial_status else 'flat color=grey-7')
                        ).classes('font-bold text-xs min-h-[44px] shrink-0')

                if can_export:
                    with ui.row().classes('items-center gap-2 flex-wrap'):
                        if can_manage:
                            ui.label('Librarian Review Mode').classes(
                                'text-xs font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 px-3 py-1 rounded-full'
                            )

                        async def export_fmlibs002():
                            data = await mongo_db.get_requisitions(
                                status=filters['status'] if filters['status'] != 'All' else None,
                                limit=500,
                            )
                            if not data:
                                ui.notify('No requisitions to export', type='warning')
                                return
                            from core.utils.security_utils import safe_js_string
                            csv_text = mongo_db.export_fmlibs002_csv(data)
                            b64 = base64.b64encode(csv_text.encode('utf-8')).decode('utf-8')
                            fn = f"NEMSU_FM-LIBS-002_Book_Requests_{filters['status']}.csv"
                            ui.run_javascript(
                                f"const a=document.createElement('a');a.href='data:text/csv;base64,{b64}';a.download={safe_js_string(fn)};a.click();"
                            )
                            ui.notify('FM-LIBS-002 Book Requests exported!', type='positive')

                        ui.button('Export FM-LIBS-002 (CSV)', icon='download', on_click=export_fmlibs002).props(
                            'outline rounded-xl color=indigo size=sm no-caps data-testid="export-fmlibs-btn"'
                        ).classes('min-h-[44px] text-xs font-bold')

            with ui.expansion('Request filters', icon='filter_list').classes(
                'libre-disclosure w-full rounded-xl border border-slate-200'
            ).props('dense'):
                # Scope, Format & Sort controls (Q8)
                with ui.row().classes('w-full items-center gap-2.5 flex-wrap'):
                    scope_options = (
                        {'all': 'All Campus', 'mine': 'My Requests', 'student': 'Students', 'faculty': 'Faculty'}
                        if can_manage
                        else {'all': 'All Campus', 'mine': 'My Requests'}
                    )

                    async def on_scope_change(e):
                        filters['scope'] = e.value
                        await load_requisitions_list()

                    ui.toggle(scope_options, value=filters['scope'], on_change=on_scope_change).props(
                        'unelevated no-caps toggle-color=indigo color=slate-100 text-color=slate-700'
                    ).classes('rounded-xl border border-slate-200 text-xs')

                    async def on_format_change(e):
                        filters['format'] = e.value
                        await load_requisitions_list()

                    ui.select(
                        ['All'] + FORMAT_OPTIONS,
                        value=filters['format'],
                        label='Format',
                        on_change=on_format_change,
                    ).props('outlined dense rounded options-dense').classes('w-44 text-xs')

                    async def on_sort_change(e):
                        filters['sort'] = e.value
                        await load_requisitions_list()

                    ui.select(
                        {'upvotes': 'Most Requested (Upvotes)', 'newest': 'Newest First'},
                        value=filters['sort'],
                        label='Sort by',
                        on_change=on_sort_change,
                    ).props('outlined dense rounded options-dense').classes('w-52 text-xs')

        # 4. Requests List
        reqs_list_container = ui.column().props('id=request-results').classes('w-full gap-3.5 scroll-mt-24')

        async def load_requisitions_list():
            reqs_list_container.clear()
            owner_filter = user_id if filters['scope'] == 'mine' else None
            role_filter = filters['scope'] if filters['scope'] in ('student', 'faculty') else None
            reqs = await mongo_db.get_requisitions(
                faculty_id=owner_filter,
                status=filters['status'] if filters['status'] != 'All' else None,
                requester_role=role_filter,
                requested_format=filters['format'] if filters['format'] != 'All' else None,
                sort_by=filters['sort'],
                limit=150,
            )

            with reqs_list_container:
                if not reqs:
                    with ui.card().classes('w-full p-3 sm:p-8 text-center bg-white border border-slate-200 rounded-2xl shadow-sm'):
                        ui.icon('post_add', size='3em').classes('text-indigo-500 mx-auto mb-3')
                        ui.label('No Book Requests Match Your Filters').classes('text-lg font-black text-slate-800 mb-1')
                    return

                for r in reqs:
                    _render_request_card(
                        r=r,
                        user_id=user_id,
                        user_name=user_name,
                        is_student=is_student,
                        can_manage=can_manage,
                        catalog_books=catalog_books,
                        on_changed=refresh_all,
                    )

        async def refresh_all():
            await refresh_summary()
            await load_requisitions_list()

        await refresh_all()

        if prefill_title:
            ui.timer(0.1, lambda t=prefill_title: trigger_new_request(t), once=True)


def _render_request_card(
    *,
    r: Dict[str, Any],
    user_id: str,
    user_name: str,
    is_student: bool,
    can_manage: bool,
    catalog_books: Dict[str, str],
    on_changed,
) -> None:
    req_id = str(r.get('id') or '')
    status = r.get('status', 'Pending Review')
    st_cls, st_icon = STATUS_BADGES.get(status, STATUS_BADGES['Pending Review'])
    req_role = (r.get('requester_role') or 'faculty').lower()
    req_format = r.get('requested_format') or 'Physical Copy'
    fmt_cls, fmt_icon = FORMAT_BADGES.get(req_format, FORMAT_BADGES['Either'])
    voters = [str(v) for v in (r.get('upvoter_ids') or [])]
    has_upvoted = user_id in voters
    upvotes = int(r.get('upvote_count', max(1, len(voters))) or 1)
    is_owner = str(r.get('faculty_id') or '') == user_id
    created_ts = r.get('created_at')
    created_str = datetime.fromtimestamp(created_ts).strftime('%b %d, %Y') if created_ts else ''
    catalog_book_id = r.get('catalog_book_id')
    admin_notes = (r.get('admin_notes') or '').strip()

    with ui.card().classes(
        'w-full p-4 sm:p-5 rounded-2xl bg-white border border-slate-200 shadow-2xs hover:shadow-md transition-shadow gap-3'
    ):
        with ui.row().classes('w-full items-start justify-between gap-3 flex-wrap'):
            # Left: Book info + badges
            with ui.column().classes('gap-1.5 flex-1 min-w-[220px]'):
                with ui.row().classes('items-center gap-1.5 flex-wrap'):
                    # Status pill
                    with ui.row().classes(f'items-center gap-1 px-2.5 py-0.5 rounded-full border text-xs font-bold {st_cls}'):
                        ui.icon(st_icon, size='14px')
                        ui.label(status)

                    # Role badge
                    role_cls = (
                        'bg-emerald-50 text-emerald-700 border-emerald-200'
                        if req_role == 'student'
                        else 'bg-indigo-50 text-indigo-700 border-indigo-200'
                    )
                    ui.label(req_role.upper()).classes(f'text-xs font-black px-2 py-0.5 rounded-full border {role_cls}')

                    # Format badge (Online vs Physical)
                    with ui.row().classes(f'items-center gap-1 px-2 py-0.5 rounded-full border text-xs font-bold {fmt_cls}'):
                        ui.icon(fmt_icon, size='14px')
                        ui.label(req_format)

                    if r.get('course_code'):
                        ui.label(r['course_code']).classes(
                            'text-xs font-mono font-bold text-slate-700 bg-slate-100 border border-slate-200 px-2 py-0.5 rounded-md'
                        )

                ui.label(r.get('book_title', 'Untitled Book')).classes('text-base sm:text-lg font-black text-slate-900 leading-snug')
                meta_parts = [f"by {r.get('author', 'Unknown Author')}"]
                if r.get('edition_year'):
                    meta_parts.append(r['edition_year'])
                if r.get('department'):
                    meta_parts.append(r['department'])
                if created_str:
                    meta_parts.append(created_str)
                ui.label(' · '.join(meta_parts)).classes('text-xs text-slate-600')

                # Requester attribution (privacy: hide email from student viewers!)
                req_name = r.get('faculty_name') or 'Member'
                if is_student:
                    by_line = f"Requested by {req_name}"
                else:
                    email_part = f" ({r.get('email')})" if r.get('email') else ""
                    by_line = f"Requested by {req_name}{email_part}"
                ui.label(by_line).classes('text-xs font-medium text-slate-600')

                if r.get('justification'):
                    ui.label(f'"{r["justification"]}"').classes('text-xs text-slate-700 italic mt-0.5')

                if admin_notes:
                    with ui.row().classes('items-center gap-1.5 mt-1 px-3 py-1.5 rounded-xl bg-slate-50 border border-slate-200'):
                        ui.icon('info', size='16px').classes('text-indigo-600 shrink-0')
                        ui.label(f'Library Note: {admin_notes}').classes('text-xs font-semibold text-slate-700')

            # Right: Upvote button + Action controls
            with ui.column().classes('items-end gap-2 shrink-0'):
                async def on_upvote(target_id=req_id):
                    res = await mongo_db.toggle_requisition_upvote(target_id, user_id)
                    if res.get('success'):
                        await on_changed()

                upvote_props = (
                    'unelevated rounded-xl color=indigo no-caps'
                    if has_upvoted
                    else 'outline rounded-xl color=indigo no-caps'
                )
                ui.button(
                    f"+1 · {upvotes}" if not has_upvoted else f"Voted · {upvotes}",
                    icon='thumb_up',
                    on_click=on_upvote,
                ).props(f'{upvote_props} size=sm data-testid="upvote-request-btn"').classes(
                    'min-h-[40px] font-bold px-3 text-xs'
                ).tooltip('Upvote to signal demand for this book')

                with ui.row().classes('items-center gap-1.5 flex-wrap justify-end'):
                    if catalog_book_id:
                        ui.button(
                            'Open in Catalog',
                            icon='menu_book',
                            on_click=lambda bid=catalog_book_id: ui.navigate.to(f'/book/{bid}'),
                        ).props('unelevated rounded-xl color=positive size=sm no-caps').classes(
                            'min-h-[38px] text-xs font-bold px-3'
                        )

                    if is_owner and status == 'Pending Review':
                        async def on_withdraw(target_id=req_id):
                            res = await mongo_db.cancel_requisition(target_id, user_id)
                            if res.get('success'):
                                ui.notify('Request withdrawn.', type='info')
                                await on_changed()
                            else:
                                ui.notify(res.get('error', 'Could not withdraw request.'), type='warning')

                        ui.button('Withdraw', icon='delete_outline', on_click=on_withdraw).props(
                            'flat rounded-xl color=red-7 size=sm no-caps data-testid="withdraw-request-btn"'
                        ).classes('min-h-[38px] text-xs font-bold px-2.5')

                    if can_manage:
                        ui.button(
                            'Review / Update',
                            icon='rate_review',
                            on_click=lambda doc=r: open_staff_review_dialog(
                                req_doc=doc,
                                reviewer_name=user_name,
                                catalog_books=catalog_books,
                                on_updated=on_changed,
                            ),
                        ).props('outline rounded-xl color=indigo size=sm no-caps').classes(
                            'min-h-[38px] text-xs font-bold px-3'
                        )
