from nicegui import ui, app
from core.auth.jwt_handler import clear_user_session, get_current_user_role


def sidebar(chat_interface=None) -> ui.left_drawer:
    """
    Role-Based Global Navigation Sidebar:
    Optimized for mobile-first touch access as the sole application navigation menu.
    Dynamically renders personalized navigation trees tailored to
    Student, Faculty, Librarian, and Administrator personas.
    Complies with SRS Chapter 1 & 2 4-Tier RBAC architecture.
    """
    user_role = get_current_user_role()
    is_admin = user_role == 'admin'
    is_librarian = user_role in ['admin', 'librarian']

    with ui.left_drawer(value=False, fixed=True).props('bordered overlay elevated behavior=mobile').classes(
        'bg-white border-r border-slate-200 flex flex-col w-[285px] max-w-[85vw] shadow-2xl h-full select-none'
    ) as drawer:

        # 1. DRAWER HEADER & BRANDING (Mobile & Desktop slide-over banner)
        with ui.row().classes(
            'w-full min-h-[4.25rem] items-center justify-between flex-nowrap no-wrap gap-2 px-3.5 sm:px-4 pb-3 '
            'pt-[max(0.75rem,env(safe-area-inset-top,0.75rem))] border-b border-slate-200 flex-none bg-slate-50/60'
        ):
            with ui.row().props('data-libre-nav="/"').classes('items-center gap-2.5 flex-1 min-w-0 flex-nowrap no-wrap cursor-pointer active:scale-[0.98] transition-transform duration-100').on(
                'click', lambda: (drawer.hide(), ui.navigate.to('/'))
            ):
                with ui.element('div').classes('p-1.5 rounded-xl bg-sky-50 flex items-center justify-center border border-sky-100/80 shadow-xs shrink-0'):
                    ui.image('/static/Libre-Library_icon.svg').classes('w-7 h-7 object-contain').props('no-spinner')
                with ui.column().classes('gap-0.5 min-w-0 flex-1'):
                    ui.label('Libre Library').classes('text-base sm:text-lg font-black text-slate-900 tracking-tight leading-none truncate w-full')
                    ui.label('Knowledge Archive').classes('text-xs font-semibold text-slate-600 uppercase tracking-wide leading-none truncate w-full')

            with ui.button(icon='close', on_click=drawer.hide) \
                    .props('flat round dense color=grey-7 size=md aria-label="Close navigation sidebar"') \
                    .classes('min-w-[44px] min-h-[44px] rounded-full hover:bg-slate-200/70 text-slate-600 transition-colors shrink-0 ml-auto'):
                ui.tooltip('Close Menu')

        # 2. DYNAMIC NAVIGATION LINKS (Role-Specific, Hick's & Jakob's Law, <nav> landmark)
        with ui.element('nav').props('aria-label="Main navigation"').classes(
            'w-full p-3 sm:p-4 flex flex-col gap-1.5 flex-grow overflow-y-auto no-scrollbar touch-pan-y overscroll-contain'
        ):

            current_path = app.storage.client.get('page_path', '/')

            def nav_link(text: str, icon: str, target: str, badge_text: str = None):
                is_active = (current_path == target) or (target != '/' and str(current_path).startswith(target))
                base_classes = (
                    'w-full flex items-center justify-between px-3.5 py-2.5 min-h-[46px] rounded-xl '
                    'transition-[transform,background-color,color] duration-150 ease-out no-underline group cursor-pointer select-none active:scale-[0.98]'
                )
                if is_active:
                    color_classes = 'bg-indigo-50/90 text-indigo-700 font-bold shadow-xs border border-indigo-100/80'
                else:
                    color_classes = 'text-slate-700 hover:bg-slate-100/90 active:bg-slate-100 hover:text-slate-900 font-medium'

                def on_navigate():
                    drawer.hide()
                    ui.navigate.to(target)

                item = ui.element('div').props(
                    f'role="link" tabindex="0" data-libre-nav="{target}" aria-current="{"page" if is_active else "false"}"'
                ).classes(f'{base_classes} {color_classes}').on('click', on_navigate).on('keydown.enter', on_navigate)
                with item:
                    with ui.row().classes('items-center gap-3 min-w-0'):
                        if icon.endswith('.svg') or '/' in icon:
                            ui.image(icon).classes('w-5 h-5 object-contain group-hover:scale-105 transition-transform shrink-0').props('no-spinner alt=""')
                        else:
                            ui.icon(icon).classes('text-xl group-hover:scale-105 transition-transform shrink-0')
                        ui.label(text).classes('text-sm truncate')
                    if badge_text:
                        ui.label(badge_text).classes('text-xs font-bold px-1.5 py-0.5 rounded-md bg-indigo-100 text-indigo-700 shrink-0')

            # -------------------------------------------------------------
            # SECTION 1: LIBRARY (Hick's & Jakob's Law: plain names)
            # -------------------------------------------------------------
            ui.label('LIBRARY').classes('text-xs font-bold text-slate-600 uppercase px-2 mt-1 mb-0.5 tracking-widest')
            nav_link('Home', 'dashboard', '/')
            nav_link('Catalog', 'library_books', '/books')
            if user_role == 'student':
                nav_link('Library Pass', 'badge', '/attendance')

            # -------------------------------------------------------------
            # SECTION 2: STUDY
            # -------------------------------------------------------------
            ui.label('STUDY').classes('text-xs font-bold text-slate-600 uppercase px-2 mt-3 mb-0.5 tracking-widest')
            nav_link('TARS AI Librarian', '/static/tars_icon.svg', '/chat')
            nav_link('Study Planner', 'event_note', '/planner')
            nav_link('AI Summarizer', 'summarize', '/summarizer')

            # -------------------------------------------------------------
            # SECTION 3: OPERATIONS (Role-Specific)
            # -------------------------------------------------------------
            if user_role == 'faculty':
                ui.label('OPERATIONS').classes('text-xs font-bold text-slate-600 uppercase px-2 mt-3 mb-0.5 tracking-widest')
                nav_link('Book Requisitions', 'post_add', '/requisitions')
                nav_link('Library Pass', 'badge', '/attendance')
                nav_link('Program Analytics', 'insights', '/analytics')

            elif is_librarian:
                ui.label('OPERATIONS').classes('text-xs font-bold text-slate-600 uppercase px-2 mt-3 mb-0.5 tracking-widest')
                nav_link('Librarian Desk', 'local_library', '/librarian', badge_text='OPS')
                nav_link('Gate scanner', 'badge', '/attendance')
                nav_link('Add books', 'cloud_upload', '/upload')
                nav_link('Book Requisitions', 'post_add', '/requisitions')
                nav_link('Program Analytics', 'insights', '/analytics')
                if is_admin:
                    nav_link('Admin Console', 'admin_panel_settings', '/admin', badge_text='ADMIN')

        # 3. FOOTER: USER PROFILE & ROLE BADGE
        user_name = app.storage.user.get('username') or 'Account'

        # Role Visual Styling Palette
        role_styles = {
            'student': ('bg-emerald-50 text-emerald-700 border-emerald-200', 'school'),
            'faculty': ('bg-blue-50 text-blue-700 border-blue-200', 'cast_for_education'),
            'librarian': ('bg-purple-50 text-purple-700 border-purple-200', 'local_library'),
            'admin': ('bg-amber-50 text-amber-700 border-amber-200', 'admin_panel_settings'),
        }
        badge_cls, role_icon = role_styles.get(user_role, ('bg-indigo-50 text-indigo-700 border-indigo-200', 'person'))

        with ui.row().classes(
            'w-full p-3.5 pb-[max(1rem,env(safe-area-inset-bottom,1rem))] border-t border-slate-200 '
            'bg-slate-50 flex-none items-center justify-between gap-2 select-none'
        ):
            with ui.row().props('data-libre-nav="/profile"').classes('items-center gap-2.5 flex-1 min-w-0 cursor-pointer active:scale-[0.98] active:opacity-80 transition-[transform,opacity] duration-150 ease-out').on(
                'click', lambda: (drawer.hide(), ui.navigate.to('/profile'))
            ):
                with ui.element('div').classes(f'w-8 h-8 rounded-full flex items-center justify-center border {badge_cls} shadow-xs shrink-0'):
                    ui.icon(role_icon, size='16px')
                with ui.column().classes('gap-0 flex-1 min-w-0'):
                    ui.label(user_name).classes('text-xs font-bold text-slate-900 truncate w-full leading-tight')
                    with ui.row().classes('items-center gap-1'):
                        ui.label(user_role.upper()).classes(f'text-xs font-black uppercase tracking-wider px-1.5 py-0.2 rounded border {badge_cls} leading-normal')

            with ui.button(icon='logout', on_click=lambda: (clear_user_session(), ui.navigate.to('/login'))) \
                    .props('flat round dense color=grey-6 size=sm aria-label="Sign Out"') \
                    .classes('hover:text-rose-600 hover:bg-rose-50 transition-colors shrink-0'):
                ui.tooltip('Sign Out')

    return drawer