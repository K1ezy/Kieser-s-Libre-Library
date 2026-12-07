from nicegui import ui, app
from core.database.mongo_manager import mongo_db
from core.auth.jwt_handler import clear_user_session, get_current_user_role
from core.security.rbac_policy import get_circulation_policy
from components.account_center_dialog import open_account_center_dialog
from ui.theme import get_theme_mode, toggle_theme_mode
import logging

logger = logging.getLogger(__name__)

_client_avatar_refreshers = {}


def refresh_header_avatar():
    """Triggers real-time synchronization of the top navbar profile picture across the app."""
    try:
        from nicegui import context
        client_id = context.client.id
        ref = _client_avatar_refreshers.get(client_id)
        if ref:
            ref.refresh()
    except Exception as err:
        logger.debug(f"Navbar avatar refresh skipped: {err}")


def header(drawer_reference=None):
    """
    Main Application Header with glassmorphism and responsive navigation.
    """
    with ui.header().classes(
        'libre-app-header bg-white/95 backdrop-blur-md border-b border-slate-200 '
        'items-center flex-nowrap px-2 sm:px-4 md:px-6 '
        'min-h-[3.5rem] h-[calc(3.5rem+env(safe-area-inset-top,0px))] '
        'md:min-h-[4rem] md:h-[calc(4rem+env(safe-area-inset-top,0px))] '
        'pt-[env(safe-area-inset-top,0px)] '
        'fixed top-0 w-full z-40 select-none shadow-sm'
    ).props('elevated=False'):

        # 1. LEFT: SIDEBAR TOGGLE & BRAND LOGO
        with ui.row().classes('items-center gap-1 sm:gap-2 shrink-0 min-w-0 flex-nowrap'):
            if drawer_reference:
                ui.button(icon='menu', on_click=drawer_reference.toggle) \
                    .props('id="libre-menu-trigger" flat round dense color=grey-8 size=md aria-label="Open Navigation Menu" data-testid="header-menu-btn"') \
                    .classes('min-w-[44px] min-h-[44px] flex items-center justify-center hover:bg-slate-100 rounded-full transition-colors shrink-0') \
                    .tooltip('Toggle Sidebar')

            with ui.row().props('data-libre-nav="/"').classes('cursor-pointer items-center gap-2 min-w-0 group active:scale-[0.98] transition-transform duration-100 flex-nowrap').on('click', lambda: ui.navigate.to('/')):
                with ui.element('div').classes('p-1.5 rounded-xl bg-sky-50 flex items-center justify-center shrink-0 border border-sky-100/80 shadow-xs group-hover:scale-105 transition-transform'):
                    ui.image('/static/Libre-Library_icon.svg').classes('w-7 h-7 sm:w-8 sm:h-8 object-contain').props('no-spinner alt="Libre Library logo"')
                ui.label('Libre Library').classes('hidden sm:inline text-base sm:text-xl font-black text-slate-900 tracking-tight truncate')

        ui.space()

        # 2. RIGHT: HANDHELD = ACCOUNT; DESKTOP (md+) = TARS, THEME, NOTIFICATIONS, ACCOUNT
        with ui.row().classes('items-center gap-0.5 sm:gap-1.5 shrink-0 flex-nowrap'):
            with ui.button(on_click=lambda: ui.navigate.to('/chat')) \
                .props('flat round dense color=grey-7 size=md data-libre-nav="/chat" aria-label="Ask TARS AI Librarian"') \
                .tooltip('Ask TARS AI Librarian') \
                .classes('libre-md-up inline-flex min-w-[44px] min-h-[44px] p-1'):
                ui.image('/static/tars_icon.svg').classes('w-5 h-5 object-contain').props('no-spinner alt=""')

            # Theme toggle (desktop header; consolidated inside Account menu below 768px)
            theme_icon = 'light_mode' if get_theme_mode() == 'dark' else 'dark_mode'
            theme_btn = ui.button(icon=theme_icon) \
                .props('flat round dense color=grey-7 size=md aria-label="Toggle dark mode" data-testid="header-theme-btn"') \
                .classes('libre-md-up inline-flex min-w-[44px] min-h-[44px]')
            theme_btn.tooltip('Toggle Light / Dark Theme')

            def _sync_header_theme_icon(mode: str):
                theme_btn.props(f'icon={"light_mode" if mode == "dark" else "dark_mode"}')

            def _on_toggle_theme():
                new_mode = toggle_theme_mode()
                _sync_header_theme_icon(new_mode)
                ui.notify(f'Switched to {new_mode} theme', type='info', position='bottom-right', timeout=1500)

            theme_btn.on_click(_on_toggle_theme)

            # In-app notifications popover (desktop header; consolidated inside Account menu below 768px)
            notif_btn = ui.button(icon='notifications') \
                .props('flat round dense color=grey-7 size=md aria-label="View library notifications" data-testid="header-notif-btn"') \
                .classes('libre-md-up inline-flex min-w-[44px] min-h-[44px] relative')
            notif_btn.tooltip('Notifications')
            notif_state = {'count': 0, 'active_loans': 0}
            quota_label_ref = {'el': None}
            with notif_btn:
                notif_badge = ui.badge('', color='red').props('floating rounded').classes('hidden')
                with ui.menu().props('anchor="bottom right" self="top right" transition-show="jump-down" transition-hide="jump-up" transition-duration="160"').classes(
                    'surface-card shadow-2xl rounded-2xl p-3 w-72 max-w-[90vw]'
                ):
                    ui.label('Notifications').classes('text-sm font-bold text-primary-ink mb-2')
                    notif_list = ui.column().classes('w-full gap-2')
                    with notif_list:
                        ui.label('Checking loans & updates...').classes('text-xs text-muted-ink')

            async def _load_notifications():
                try:
                    uid = app.storage.user.get('user_id')
                    if not uid:
                        return
                    items = []
                    loans = await mongo_db.get_user_active_loans(uid)
                    notif_state['active_loans'] = len(loans)
                    if quota_label_ref['el'] is not None:
                        max_loans = get_circulation_policy(get_current_user_role()).max_active_loans
                        quota_label_ref['el'].set_text(f'{len(loans)} / {max_loans} loans')
                    from datetime import datetime, timezone
                    now = datetime.now(timezone.utc)
                    for ln in loans[:5]:
                        raw_due = ln.get('due_date')
                        due_dt = None
                        if isinstance(raw_due, datetime):
                            due_dt = raw_due if raw_due.tzinfo is not None else raw_due.replace(tzinfo=timezone.utc)
                        elif isinstance(raw_due, (int, float)) and raw_due > 0:
                            due_dt = datetime.fromtimestamp(float(raw_due), tz=timezone.utc)
                        if due_dt is not None:
                            days_left = (due_dt - now).days
                            title = ln.get('book_title') or ln.get('title') or 'Borrowed book'
                            if days_left < 0:
                                items.append((f'Overdue: {title}', 'Return or renew soon', '/books', 'text-red-600'))
                            elif days_left <= 3:
                                items.append((f'Due in {max(0, days_left)}d: {title}', 'Open to renew loan', '/books', 'text-amber-600'))
                    notif_state['count'] = len(items)
                    notif_list.clear()
                    with notif_list:
                        if not items:
                            ui.label('All caught up — no urgent loans or alerts.').classes('text-xs text-muted-ink py-2')
                        else:
                            notif_badge.set_text(str(len(items)))
                            notif_badge.classes(remove='hidden')
                            for title_txt, sub_txt, href, tone in items:
                                with ui.column().classes(
                                    'w-full gap-0.5 p-2 rounded-xl hover:bg-slate-100 cursor-pointer'
                                ).on('click', lambda target=href: ui.navigate.to(target)):
                                    ui.label(title_txt).classes(f'text-xs font-bold {tone}')
                                    ui.label(sub_txt).classes('text-xs text-muted-ink')
                except Exception as exc:
                    logger.debug("Notification loader skipped: %s", exc)

            ui.timer(0.3, _load_notifications, once=True)

            user_name = app.storage.user.get('username') or 'Account'
            full_name = app.storage.user.get('name') or user_name
            user_role = get_current_user_role()

            def _get_header_initials(name_val: str, user_val: str) -> str:
                clean = (name_val or user_val or 'AD').strip()
                parts = clean.split()
                if len(parts) >= 2:
                    return f"{parts[0][0]}{parts[1][0]}".upper()
                return clean[:2].upper() if clean else 'AD'

            initials = _get_header_initials(full_name, user_name)

            # Lazy background sync for users with active sessions before storage migration
            if (
                ('avatar_url' not in app.storage.user or not app.storage.user.get('institutional_id'))
                and app.storage.user.get('user_id')
            ):
                async def _sync_missing_avatar():
                    try:
                        u_profile = await mongo_db.get_user_profile(user_id=app.storage.user.get('user_id'))
                        if u_profile:
                            app.storage.user['avatar_url'] = u_profile.get('avatar_url') or ''
                            app.storage.user['cover_url'] = u_profile.get('cover_url') or ''
                            app.storage.user['name'] = u_profile.get('name') or ''
                            inst = u_profile.get('institutional_id') or u_profile.get('student_id') or ''
                            if inst:
                                app.storage.user['institutional_id'] = inst
                            refresh_header_avatar()
                    except Exception:
                        pass
                ui.timer(0.05, _sync_missing_avatar, once=True)

            @ui.refreshable
            def render_navbar_avatar():
                avatar_url = app.storage.user.get('avatar_url')
                inst_id = str(app.storage.user.get('institutional_id') or app.storage.user.get('student_id') or '').strip()
                max_loans = get_circulation_policy(user_role).max_active_loans
                with ui.button().props('flat round dense no-caps size=md aria-label="Open account menu" data-testid="header-account-btn"').classes('p-0.5 ml-0.5 sm:ml-1 relative group min-w-[44px] min-h-[44px] active:scale-[0.96] transition-transform duration-100'):
                    # 1. Profile Photo Wrapper with fallback initials
                    with ui.element('div').classes(
                        'relative w-8 h-8 rounded-full border border-slate-200 shadow-xs '
                        'navbar-avatar overflow-hidden shrink-0 flex items-center justify-center bg-slate-100'
                    ):
                        if avatar_url:
                            ui.image(avatar_url).classes('w-full h-full object-cover rounded-full').props('no-spinner')
                        else:
                            ui.element('div').classes(
                                'w-full h-full bg-gradient-to-tr from-indigo-600 to-violet-500 '
                                'flex items-center justify-center text-white text-xs font-bold select-none'
                            ).text = initials

                    # 2. Dynamic 10px Green Online Status Ring / Dot
                    ui.element('span').classes(
                        'absolute bottom-0 right-0 w-2.5 h-2.5 rounded-full bg-emerald-500 '
                        'border-2 border-white ring-1 ring-emerald-500/20 pointer-events-none'
                    )

                    # 3. Dropdown Menu
                    with ui.menu().props('anchor="bottom right" self="top right" transition-show="jump-down" transition-hide="jump-up" transition-duration="160"').classes(
                        'surface-card shadow-2xl border border-slate-200 rounded-2xl p-2 min-w-[248px]'
                    ):
                        # Read-only identity & standing header (single Account Profile item below handles /profile)
                        with ui.row().classes(
                            'px-3 py-2 border-b border-slate-100 mb-1 items-center gap-2.5'
                        ):
                            with ui.element('div').classes(
                                'w-9 h-9 rounded-full overflow-hidden border border-slate-200 shrink-0 flex items-center justify-center bg-slate-100 shadow-xs'
                            ):
                                if avatar_url:
                                    ui.image(avatar_url).classes('w-full h-full object-cover')
                                else:
                                    ui.element('div').classes(
                                        'w-full h-full bg-indigo-600 flex items-center justify-center text-white text-xs font-bold'
                                    ).text = initials
                            with ui.column().classes('gap-0.5 flex-1 min-w-0'):
                                ui.label(user_name).classes('text-xs font-bold text-slate-900 truncate w-full')
                                role_line = f'{user_role.upper()} · {inst_id}' if inst_id else user_role.upper()
                                ui.label(role_line).classes('text-xs font-bold text-indigo-600 tracking-wide truncate w-full')
                                quota_label_ref['el'] = ui.label(
                                    f"{notif_state['active_loans']} / {max_loans} loans"
                                ).props('data-testid="account-menu-quota"').classes('text-xs font-medium text-slate-600')

                        with ui.menu_item(on_click=lambda: ui.navigate.to('/profile')).props('data-libre-nav="/profile" data-testid="account-menu-profile"').classes(
                            'rounded-xl text-slate-800 font-semibold text-xs hover:bg-slate-100 min-h-[44px]'
                        ):
                            with ui.row().classes('items-center gap-2.5'):
                                ui.icon('person', size='18px').classes('text-indigo-600')
                                ui.label('Account Profile').classes('text-xs font-semibold text-slate-800')

                        with ui.menu_item(
                            on_click=open_account_center_dialog
                        ).props('data-testid="account-menu-accessibility"').classes(
                            'rounded-xl text-slate-800 font-semibold text-xs hover:bg-slate-100 min-h-[44px]'
                        ):
                            with ui.row().classes('items-center gap-2.5'):
                                ui.icon('accessibility_new', size='18px').classes('text-indigo-600')
                                ui.label('Accessibility & Settings').classes('text-xs font-semibold text-slate-800')

                        # Handheld-consolidated controls (Theme & Notifications inside Account below 768px)
                        with ui.menu_item(on_click=_on_toggle_theme).props('data-testid="account-menu-theme"').classes(
                            'libre-md-down rounded-xl text-slate-800 font-semibold text-xs hover:bg-slate-100 min-h-[44px]'
                        ):
                            with ui.row().classes('items-center gap-2.5'):
                                ui.icon('dark_mode' if get_theme_mode() != 'dark' else 'light_mode', size='18px').classes('text-slate-600')
                                ui.label('Switch Light / Dark Theme').classes('text-xs font-semibold text-slate-800')

                        def _open_mobile_notifications():
                            msg = (
                                f"You have {notif_state['count']} loan alert(s). Opening your catalog..."
                                if notif_state['count']
                                else 'All caught up — no urgent loans or alerts.'
                            )
                            ui.notify(msg, type='info')
                            if notif_state['count']:
                                ui.navigate.to('/books')

                        with ui.menu_item(on_click=_open_mobile_notifications).props('data-testid="account-menu-notifs"').classes(
                            'libre-md-down rounded-xl text-slate-800 font-semibold text-xs hover:bg-slate-100 min-h-[44px]'
                        ):
                            with ui.row().classes('items-center gap-2.5'):
                                ui.icon('notifications', size='18px').classes('text-slate-600')
                                ui.label('Notifications').classes('text-xs font-semibold text-slate-800')

                        ui.separator().classes('my-1')
                        def sign_out():
                            clear_user_session()
                            ui.notify("Signed out successfully.", type='info')
                            ui.navigate.to('/login')
                        with ui.menu_item(on_click=sign_out).classes(
                            'rounded-xl text-rose-600 font-bold text-xs hover:bg-rose-50'
                        ):
                            with ui.row().classes('items-center gap-2.5'):
                                ui.icon('logout', size='18px').classes('text-rose-600')
                                ui.label('Sign Out').classes('text-xs font-bold text-rose-600')

            try:
                from nicegui import context
                _client_avatar_refreshers[context.client.id] = render_navbar_avatar
            except Exception:
                pass

            render_navbar_avatar()