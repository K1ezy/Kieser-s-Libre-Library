"""Personal library actions displayed on the profile overview."""

from html import escape
from urllib.parse import quote

from nicegui import ui

from core.security.rbac_policy import Permission, UserRole, has_permission


def _action_card(title: str, icon: str, detail: str, label: str, href: str) -> None:
    with ui.element('article').classes(
        'min-w-0 flex flex-col gap-1 sm:gap-2 p-2 sm:p-4 rounded-xl border surface-card'
    ).style('border-color: var(--border)'):
        with ui.row().classes('items-center gap-2 flex-nowrap'):
            ui.icon(icon, size='20px').classes('text-indigo-500 shrink-0').props('aria-hidden=true')
            ui.html(escape(title), sanitize=False, tag='h3').classes('text-sm font-bold text-primary-ink')
        ui.label(detail).classes('text-sm text-muted-ink break-words line-clamp-2 sm:line-clamp-none')
        with ui.row().classes('mt-auto'):
            ui.link(label, href).classes(
                'inline-flex items-center min-h-[44px] py-1 text-sm break-words font-semibold underline text-primary-ink'
            )


def render_profile_overview(
    role: UserRole,
    loans: list[dict],
    requests: list[dict],
    reading_book: dict,
    course_resource: dict,
) -> None:
    is_faculty = role is UserRole.FACULTY and has_permission(role, Permission.SUBMIT_REQUISITION_FM_LIBS_002)
    with ui.element('section').props('aria-label="My Library"').classes('w-full py-2 sm:py-5'):
        ui.html('My Library', sanitize=False, tag='h2').classes('text-base font-bold text-primary-ink mb-2 sm:mb-3')
        desktop_columns = 'lg:grid-cols-4' if role in (UserRole.LIBRARIAN, UserRole.ADMIN) else 'lg:grid-cols-3'
        with ui.element('div').classes(f'grid grid-cols-2 {desktop_columns} gap-2 sm:gap-3'):
            if role is UserRole.STUDENT:
                book_id = reading_book.get('id') or reading_book.get('_id')
                _action_card(
                    'Continue reading', 'menu_book',
                    str(reading_book.get('title') or 'Your saved reading position will appear here.'),
                    'Resume reading' if book_id else 'Browse the catalog',
                    f'/read/{quote(str(book_id), safe="")}' if book_id else '/books',
                )

            if role is UserRole.STUDENT or is_faculty:
                latest = requests[0] if requests else None
                detail = (
                    f"{latest.get('book_title') or 'Book request'} · {latest.get('status') or 'Status unavailable'}"
                    if latest else 'Your latest submission will appear here.'
                )
                _action_card(
                    'Book requests' if role is UserRole.STUDENT else 'Curriculum requisitions',
                    'assignment', detail, 'View my requests', '/requisitions?scope=mine',
                )

            if is_faculty:
                linked_book_id = course_resource.get('catalog_book_id')
                _action_card(
                    'Course resources', 'school',
                    str(course_resource.get('book_title') or 'Linked titles appear here once available in the library.'),
                    'Open course resource' if linked_book_id else 'View available titles',
                    f'/book/{quote(str(linked_book_id), safe="")}' if linked_book_id else (
                        '/requisitions?scope=mine&status=Available%20in%20Library'
                    ),
                )

            if role is UserRole.LIBRARIAN:
                if has_permission(role, Permission.OPERATE_CIRCULATION_DESK):
                    _action_card('Circulation Desk', 'local_library', 'Manage checkouts and returns.',
                                 'Open Circulation Desk', '/librarian')
                if has_permission(role, Permission.OPERATE_GATE_TERMINAL):
                    _action_card('Gate Scanner', 'qr_code_scanner', 'Scan library entrance passes.',
                                 'Open Gate Scanner', '/attendance?view=scanner')
                if has_permission(role, Permission.REVIEW_REQUISITION_FM_LIBS_002):
                    _action_card('Request review', 'assignment', 'Review pending book requests.',
                                 'Open review queue', '/requisitions?status=Pending%20Review')

            if role is UserRole.ADMIN and has_permission(role, Permission.MANAGE_RBAC_USERS):
                _action_card('Admin Console', 'admin_panel_settings', 'View system diagnostics and maintenance tools.',
                             'Open Admin Console', '/admin')
                _action_card('Account management', 'manage_accounts', 'Manage user accounts and roles.',
                             'Manage accounts', '/admin?section=accounts')
                if has_permission(role, Permission.MANAGE_CHROMADB_VECTORS):
                    _action_card('Indexing status', 'storage', 'Check catalog indexing and vector health.',
                                 'View indexing status', '/admin?section=indexing')

            due = loans[0] if loans else None
            if due:
                title = due.get('book_title') or 'Library book'
                days = due.get('days_remaining', 0)
                if due.get('is_overdue'):
                    summary = 'Overdue'
                elif days == 0:
                    summary = 'Due within 24 hours'
                elif days == 1:
                    summary = 'Due in 1 day'
                else:
                    summary = f'Due in {days} days'
                detail = f'{title} · {summary}'
            else:
                detail = 'No active loans.'

            _action_card('My loans', 'book', detail, 'View my loans', '#my-loans')
