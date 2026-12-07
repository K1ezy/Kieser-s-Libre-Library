from nicegui import ui, app
from datetime import datetime
from html import escape
from core.auth.jwt_handler import get_current_user_role
from core.database.mongo_manager import mongo_db
from core.security.rbac_policy import UserRole
from components.account_center_dialog import open_account_center_dialog
from components.sidebar import sidebar
from components.header import header, refresh_header_avatar
import asyncio
from typing import Dict, Any

from components.profile import (
    ROLE_CONFIGS,
    get_user_initials,
    render_pvc_id_card,
    open_avatar_modal,
    open_cover_modal,
    render_profile_stats,
    PROGRAM_OPTIONS,
    YEAR_LEVEL_OPTIONS,
)
from components.profile.overview import render_profile_overview
from components.profile.physical_id_modal import open_physical_id_modal

__all__ = [
    'ROLE_CONFIGS',
    'get_user_initials',
    'PROGRAM_OPTIONS',
    'YEAR_LEVEL_OPTIONS',
    'UserProfile',
    'profile_page',
]


class UserProfile:
    def __init__(self):
        self.profile_data: Dict[str, Any] = {}
        self.stats: Dict[str, Any] = {}
        self.active_loans: list = []
        self.role = UserRole.normalize(get_current_user_role())
        self.requests: list[dict] = []
        self.reading_book: dict = {}
        self.course_resource: dict = {}
        self.is_editing: bool = False

        # Input handles for editing
        self.name_input = None
        self.headline_input = None
        self.bio_input = None
        self.id_input = None
        self.program_input = None
        self.year_input = None
        self.dept_input = None
        self.branch_input = None

    async def load_data(self):
        """Loads profile, stats, and active circulation loans strictly isolated to the current user."""
        user_id = app.storage.user.get('user_id')
        self.profile_data, self.stats, reading_history, self.active_loans = await asyncio.gather(
            mongo_db.get_user_profile(user_id=user_id),
            mongo_db.get_library_stats(user_id=user_id),
            mongo_db.get_reading_history(user_id=user_id),
            mongo_db.get_user_active_loans(user_id=user_id) if user_id else asyncio.sleep(0, result=[]),
        )
        if user_id:
            await self.load_overview_data(str(user_id), reading_history)
            try:
                from core.services.user_telemetry import telemetry_engine
                acct_key = str(
                    (self.profile_data or {}).get('email')
                    or (self.profile_data or {}).get('username')
                    or app.storage.user.get('username')
                    or ''
                ).strip().lower()
                if acct_key:
                    app.storage.user['email'] = (self.profile_data or {}).get('email') or app.storage.user.get('email') or ''
                # Auto-heal SQLite from durable MongoDB mirror if any historical dates are missing locally
                mongo_hist = await mongo_db.fetch_telemetry_history(user_id=str(user_id), account_key=acct_key)
                if mongo_hist:
                    telemetry_engine.hydrate_from_mongo_records(str(user_id), acct_key, mongo_hist)
                telemetry_engine.record_session_login(str(user_id), account_key=acct_key)
                if reading_history:
                    telemetry_engine.sync_from_mongo_progress(str(user_id), reading_history)
                # Mirror latest durable SQLite history back to MongoDB (append-only, monotonic)
                mirror_rows = telemetry_engine.build_mirror_payload(str(user_id), account_key=acct_key)
                if mirror_rows:
                    await mongo_db.mirror_telemetry_history(str(user_id), acct_key, mirror_rows)
            except Exception:
                pass
        if self.profile_data:
            if self.profile_data.get('avatar_url') is not None:
                app.storage.user['avatar_url'] = self.profile_data.get('avatar_url') or ''
            if self.profile_data.get('cover_url') is not None:
                app.storage.user['cover_url'] = self.profile_data.get('cover_url') or ''
            if self.profile_data.get('name'):
                app.storage.user['name'] = self.profile_data.get('name')
        self.render_content.refresh()

    async def load_overview_data(self, user_id: str, reading_history: list[dict]) -> None:
        if self.role is UserRole.STUDENT:
            self.requests = await mongo_db.get_requisitions(faculty_id=user_id, limit=1)
            recent_ids = [
                str(item['book_id']) for item in reading_history
                if item.get('book_id') and item.get('status') in ('reading', 'currently_reading')
            ][:8]
            books = await mongo_db.get_books_by_ids(recent_ids) if recent_ids else {}
            resume_id = next((book_id for book_id in recent_ids if book_id in books), None)
            self.reading_book = {'id': resume_id, 'title': books[resume_id].get('title')} if resume_id else {}
        elif self.role is UserRole.FACULTY:
            self.requests, available = await asyncio.gather(
                mongo_db.get_requisitions(faculty_id=user_id, requester_role='faculty', limit=1),
                mongo_db.get_requisitions(
                    faculty_id=user_id, requester_role='faculty', status='Available in Library', limit=10,
                ),
            )
            self.course_resource = next((request for request in available if request.get('catalog_book_id')), {})

    async def save_changes(self):
        """Persists profile and institutional ID metadata changes."""
        user_id = app.storage.user.get('user_id') or self.profile_data.get('id')
        if not user_id:
            ui.notify('Session expired. Please log in again.', type='negative')
            return ui.navigate.to('/login')

        name_val = self.name_input.value if self.name_input else self.profile_data.get('name')
        bio_val = self.bio_input.value if self.bio_input else self.profile_data.get('bio')
        head_val = self.headline_input.value if self.headline_input else self.profile_data.get('headline')
        id_val = self.id_input.value if self.id_input else (
            self.profile_data.get('institutional_id') or self.profile_data.get('student_id')
        )
        prog_val = self.program_input.value if self.program_input else self.profile_data.get('program')
        year_val = self.year_input.value if self.year_input else self.profile_data.get('year_level')
        dept_val = self.dept_input.value if self.dept_input else self.profile_data.get('department')
        branch_val = self.branch_input.value if self.branch_input else self.profile_data.get('branch')
        address_val = self.address_input.value if hasattr(self, 'address_input') and self.address_input else self.profile_data.get('address')

        await mongo_db.update_user_profile(
            user_id=user_id,
            name=name_val,
            bio=bio_val,
            headline=head_val,
            institutional_id=id_val,
            student_id=id_val,
            program=prog_val,
            year_level=year_val,
            department=dept_val,
            branch=branch_val,
            address=address_val
        )
        self.is_editing = False
        ui.notify('Profile & Institutional Credentials updated successfully!', type='positive')
        await self.load_data()

    def toggle_edit(self):
        self.is_editing = not self.is_editing
        self.render_content.refresh()

    def open_avatar_modal(self, start_in_editor: bool = False):
        user_id = app.storage.user.get('user_id') or self.profile_data.get('id')
        initials = get_user_initials(self.profile_data.get('name'), self.profile_data.get('username'))

        async def on_uploaded(url: str):
            self.profile_data['avatar_url'] = url
            app.storage.user['avatar_url'] = url or ''
            self.render_content.refresh()
            refresh_header_avatar()

        open_avatar_modal(
            user_id=user_id,
            current_avatar=self.profile_data.get('avatar_url'),
            initials=initials,
            on_uploaded=on_uploaded,
            start_in_editor=start_in_editor,
        )

    def open_cover_modal(self, start_in_editor: bool = False):
        user_id = app.storage.user.get('user_id') or self.profile_data.get('id')
        current_cover = self.profile_data.get('cover_url') or '/static/default_nemsu_cover.jpg'

        async def on_uploaded(url: str):
            self.profile_data['cover_url'] = url
            app.storage.user['cover_url'] = url or ''
            self.render_content.refresh()

        open_cover_modal(
            user_id=user_id,
            current_cover=current_cover,
            on_uploaded=on_uploaded,
            start_in_editor=start_in_editor,
        )

    async def open_inspect_id(self):
        user_id = str(app.storage.user.get('user_id') or self.profile_data.get('id') or '')
        owner_name = self.profile_data.get('name') or self.profile_data.get('username') or 'Library Member'
        inst_id = self.profile_data.get('institutional_id') or self.profile_data.get('student_id') or ''
        await open_physical_id_modal(
            target_user_id=user_id,
            owner_name=owner_name,
            inst_id=inst_id,
            id_front_url=self.profile_data.get('id_front_url') or '',
            id_back_url=self.profile_data.get('id_back_url') or '',
            on_updated=self.load_data,
        )

    @ui.refreshable
    def render_content(self):
        norm_role = self.role.value.upper()
        role_cfg = ROLE_CONFIGS[norm_role]

        user_name = self.profile_data.get('name') or self.profile_data.get('username') or 'Library Member'
        username = self.profile_data.get('username') or 'user'
        inst_id = self.profile_data.get('institutional_id') or self.profile_data.get('student_id') or '2024-001'
        program = self.profile_data.get('program') or 'BSCS'
        year_level = self.profile_data.get('year_level') or '1st Year'
        dept = self.profile_data.get('department') or 'College of Computing'
        branch = self.profile_data.get('branch') or 'Main Library Archive'
        admin_code = self.profile_data.get('admin_code') or inst_id
        address = self.profile_data.get('address') or self.profile_data.get('branch') or 'NEMSU Tandag Campus'
        avatar_url = self.profile_data.get('avatar_url')
        cover_url = self.profile_data.get('cover_url') or '/static/default_nemsu_cover.jpg'
        initials = get_user_initials(user_name, username)

        # 1. Single Unified Container Wrapping Cover Banner & Profile Details (Zero Overhang)
        with ui.element('div').classes('w-full max-w-4xl mx-auto bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden'):
            # Cover Banner (100% flush with parent container)
            with ui.element('div').classes('relative w-full h-16 sm:h-36 bg-gradient-to-r from-indigo-950 via-purple-900 to-slate-950 overflow-hidden'):
                if cover_url:
                    ui.image(cover_url).classes('w-full h-full object-cover')
                else:
                    ui.icon('auto_stories').classes('text-white/10 text-8xl absolute right-6 bottom-2 select-none pointer-events-none')

                # Cover Photo Action Controls (Adjust + Change)
                with ui.row().classes('absolute top-2 right-2 sm:top-4 sm:right-4 z-10 items-center gap-2'):
                    if cover_url:
                        ui.button(
                            icon='tune',
                            on_click=lambda: self.open_cover_modal(start_in_editor=True),
                        ).props('unelevated dense size=sm aria-label="Adjust cover photo" data-testid="adjust-cover-btn"').classes(
                            'libre-touch-target rounded-lg bg-slate-900/60 hover:bg-slate-900/85 text-white backdrop-blur-md '
                            'border border-white/20 transition-all duration-200 shadow-sm'
                        ).tooltip('Adjust & reposition cover photo (drag, zoom, rotate)')

                    ui.button('EDIT COVER', icon='photo_camera', on_click=lambda: self.open_cover_modal(False)).props(
                        'unelevated no-caps'
                    ).classes(
                        'libre-touch-target px-2 sm:px-3.5 py-1.5 rounded-lg text-xs font-semibold '
                        'bg-slate-900/60 hover:bg-slate-900/80 text-white backdrop-blur-md '
                        'border border-white/20 transition-all duration-200 shadow-sm'
                    )

            # Profile Body Content
            with ui.element('div').classes('px-3 sm:px-8 pb-5 sm:pb-8'):
                with ui.element('div').classes('flex flex-col sm:flex-row sm:items-end justify-between gap-2 sm:gap-4 pb-2 sm:pb-6 border-b border-slate-100'):
                    with ui.element('div').classes(
                        'flex gap-2 sm:gap-5 min-w-0 '
                        + ('flex-col sm:flex-row sm:items-end' if self.is_editing else 'items-start sm:items-end')
                    ):
                        # AVATAR: Outer is relative (unclipped), Inner is overflow-hidden
                        with ui.element('div').classes('relative w-24 h-20 sm:h-24 -mt-3 sm:-mt-12 shrink-0'):
                            with ui.element('div').classes(
                                'w-20 h-20 sm:w-full sm:h-full rounded-full overflow-hidden ring-4 ring-white shadow-md '
                                'bg-gradient-to-tr from-indigo-600 to-violet-500 flex items-center justify-center'
                            ):
                                if avatar_url:
                                    ui.image(avatar_url).classes('w-full h-full object-cover')
                                else:
                                    ui.label(initials).classes('text-2xl sm:text-3xl font-black text-white tracking-wider select-none')

                            # Floating Camera Badge outside overflow-hidden circle (NEVER CLIPPED)
                            ui.button(
                                icon='photo_camera',
                                on_click=lambda: self.open_avatar_modal(False),
                            ).props('round unelevated dense aria-label="Change profile photo"').classes(
                                'absolute bottom-0.5 right-0 z-10 libre-touch-target rounded-full '
                                'bg-indigo-600 hover:bg-indigo-700 text-white ring-2 ring-white '
                                'shadow-md transition-transform duration-200 hover:scale-105'
                            ).tooltip('Change Profile Photo')

                            if avatar_url:
                                ui.button(
                                    icon='tune',
                                    on_click=lambda: self.open_avatar_modal(start_in_editor=True),
                                ).props('round unelevated dense size=xs aria-label="Adjust profile photo" data-testid="adjust-avatar-btn"').classes(
                                    'absolute bottom-0.5 left-0 z-10 libre-touch-target rounded-full '
                                    'bg-slate-800/90 hover:bg-indigo-600 text-white ring-2 ring-white '
                                    'shadow-md transition-transform duration-200 hover:scale-105'
                                ).tooltip('Adjust & reposition profile photo (drag, zoom, rotate)')

                        # Profile Core Metadata
                        with ui.column().classes('mb-1 sm:mb-2 pt-2 sm:pt-0 gap-1 flex-grow min-w-0 w-full sm:w-auto items-start'):
                            if not self.is_editing:
                                with ui.row().classes('items-center gap-1.5 sm:gap-2 flex-wrap'):
                                    ui.html(escape(str(user_name)), sanitize=False, tag='h1').classes(
                                        'min-w-0 text-2xl sm:text-3xl font-black text-slate-900 leading-tight tracking-tight break-words'
                                    )
                                    with ui.element('div').classes(f'text-xs font-black px-2.5 py-0.5 rounded-full uppercase tracking-wider border {role_cfg["badge_bg"]}'):
                                        ui.label(norm_role)

                                with ui.row().classes('items-center gap-1 sm:gap-2 sm:mt-1.5 flex-wrap'):
                                    with ui.element('span').classes('text-xs font-mono font-bold text-slate-800 bg-slate-100 border border-slate-200 px-2.5 py-0.5 rounded-lg shadow-2xs'):
                                        ui.label(f"{role_cfg['id_name']}: {inst_id}")
                                    if norm_role == 'STUDENT':
                                        ui.label(f"{program} • {year_level}").classes('text-xs font-black text-emerald-700 bg-emerald-50 border border-emerald-100 px-2.5 py-0.5 rounded-lg')
                                    elif norm_role == 'FACULTY':
                                        ui.label(dept).classes('text-xs font-black text-blue-700 bg-blue-50 border border-blue-100 px-2.5 py-0.5 rounded-lg')
                                    elif norm_role == 'LIBRARIAN':
                                        ui.label(branch).classes('text-xs font-black text-purple-700 bg-purple-50 border border-purple-100 px-2.5 py-0.5 rounded-lg')
                                    elif norm_role == 'ADMIN':
                                        ui.label("System Governance").classes('text-xs font-black text-amber-700 bg-amber-50 border border-amber-100 px-2.5 py-0.5 rounded-lg')

                                    ui.label(self.profile_data.get('headline', 'Academic Scholar & Researcher')).classes('hidden sm:block text-xs text-slate-500 font-medium')
                                    with ui.row().classes('hidden sm:flex items-center gap-1 text-xs text-slate-500'):
                                        ui.icon('home', size='14px').classes('text-emerald-600')
                                        ui.label(address).classes('font-medium')
                            else:
                                self.name_input = ui.input(value=user_name, label='Full Legal Name').props('outlined dense rounded bg-color=white').classes('w-full text-sm')
                                with ui.row().classes('w-full gap-2.5 flex-wrap sm:flex-nowrap'):
                                    self.id_input = ui.input(value=inst_id, label=role_cfg['id_name']).props('outlined dense rounded bg-color=white').classes('flex-1 text-sm')
                                    if norm_role == 'STUDENT':
                                        self.program_input = ui.select(PROGRAM_OPTIONS, value=program, label='Program').props('outlined dense rounded bg-color=white options-dense').classes('w-32 text-sm')
                                        self.year_input = ui.select(YEAR_LEVEL_OPTIONS, value=year_level, label='Year Level').props('outlined dense rounded bg-color=white options-dense').classes('w-32 text-sm')
                                    elif norm_role == 'FACULTY':
                                        self.dept_input = ui.input(value=dept, label='Department / College').props('outlined dense rounded bg-color=white').classes('flex-1 text-sm')
                                    elif norm_role == 'LIBRARIAN':
                                        self.branch_input = ui.input(value=branch, label='Library Branch / Section').props('outlined dense rounded bg-color=white').classes('flex-1 text-sm')
                                    elif norm_role == 'ADMIN':
                                        self.branch_input = ui.input(value=admin_code, label='Admin Verification Code').props('outlined dense rounded bg-color=white').classes('flex-1 text-sm')

                                self.address_input = ui.input(
                                    value=address,
                                    label='Residential / Campus Address'
                                ).props('outlined dense rounded bg-color=white').classes('w-full text-sm')

                                self.headline_input = ui.input(
                                    value=self.profile_data.get('headline', 'Academic Scholar & Researcher'),
                                    label='Academic Headline / Discipline'
                                ).props('outlined dense rounded bg-color=white').classes('w-full text-sm')

                    # Action Buttons
                    if not self.is_editing:
                        ui.button('EDIT PROFILE', icon='edit', on_click=self.toggle_edit).props(
                            'outline no-caps color=grey-8 size=sm font-bold'
                        ).classes('self-start sm:self-end min-h-[44px] border border-slate-300 text-slate-700 hover:bg-slate-50 shadow-2xs rounded-lg px-4 py-1.5 transition-all')
                    else:
                        with ui.row().classes('gap-2 self-center sm:self-end mt-2'):
                            ui.button('Cancel', on_click=self.toggle_edit).props('outline rounded-lg color=grey-7 size=sm font-bold no-caps')
                            ui.button('Save Changes', icon='save', on_click=self.save_changes).props('unelevated rounded-lg color=indigo size=sm font-bold no-caps shadow-xs')

                ui.link('Show Attendance Pass', '/attendance?view=pass').classes(
                    'mt-2 sm:mt-4 inline-flex w-full sm:w-auto min-h-[44px] items-center justify-center '
                    'rounded-lg bg-indigo-600 hover:bg-indigo-700 px-4 py-2 text-sm font-semibold text-white no-underline'
                ).props('data-testid=profile-attendance-pass')

                render_profile_overview(
                    self.role, self.active_loans, self.requests, self.reading_book, self.course_resource,
                )

                # Institutional Digital PVC ID Badge
                with ui.element('div').classes('mt-2'):
                    render_pvc_id_card(
                        user_name=user_name,
                        norm_role=norm_role,
                        role_cfg=role_cfg,
                        inst_id=inst_id,
                        program=program,
                        year_level=year_level,
                        dept=dept,
                        branch=branch,
                        admin_code=admin_code,
                        avatar_url=avatar_url,
                        initials=initials,
                        address=address,
                        on_inspect_id=self.open_inspect_id,
                    )

                # 4. Biography Section
                ui.separator().classes('my-6 opacity-60')
                ui.label('BIOGRAPHY & RESEARCH INTERESTS').classes('text-xs font-bold uppercase tracking-wider text-slate-600 mb-2')
                if not self.is_editing:
                    ui.label(self.profile_data.get('bio', 'Dedicated learner and researcher utilizing Libre-Library.')).classes('text-slate-700 leading-relaxed text-sm sm:text-base break-words')
                else:
                    self.bio_input = ui.textarea(value=self.profile_data.get('bio', ''), label='Personal Bio / Research Goals').props('outlined rounded bg-color=white').classes('w-full text-sm')

                # 5. Activity & Subsystem Stats
                ui.separator().classes('my-6 opacity-60')
                acct_key = str(self.profile_data.get('email') or username or '').strip().lower()
                render_profile_stats(self.stats, account_key=acct_key)

                # 6. Physical Book Circulation Loans
                ui.separator().classes('my-6 opacity-60')
                self.render_borrowed_books_section(norm_role)

                with ui.row().classes('mt-6'):
                    ui.button('Account settings', icon='settings', on_click=open_account_center_dialog).props(
                        'flat no-caps color=indigo'
                    ).classes('min-h-[44px]')

    def render_borrowed_books_section(self, norm_role: str):
        is_faculty = norm_role == "FACULTY"
        quota = 10 if is_faculty else 3
        loan_term_days = 30 if is_faculty else 7
        count = len(self.active_loans)

        with ui.column().classes('w-full gap-4 scroll-mt-24').props('id=my-loans'):
            with ui.row().classes('w-full justify-between items-center flex-wrap gap-2'):
                with ui.row().classes('items-center gap-2'):
                    with ui.element('div').classes('p-2 rounded-xl bg-indigo-50 text-indigo-600 border border-indigo-100'):
                        ui.icon('local_library', size='20px')
                    with ui.column().classes('gap-0'):
                        ui.label('MY BORROWED BOOKS').classes('text-xs font-black uppercase tracking-wider text-slate-700')
                        ui.label('Physical Circulation Loans & Return Tracking').classes('text-xs text-slate-600')
                
                with ui.row().classes('items-center gap-1.5'):
                    with ui.element('span').classes(
                        'text-xs font-bold px-3 py-1 rounded-full border '
                        + ('bg-emerald-50 text-emerald-700 border-emerald-200' if count < quota else 'bg-amber-50 text-amber-700 border-amber-200')
                    ):
                        ui.label(f"{count} / {quota} Active Loans ({loan_term_days}-Day Loan Terms)")

            if not self.active_loans:
                with ui.element('div').classes(
                    'w-full p-8 rounded-2xl bg-slate-50 border border-dashed border-slate-200 flex flex-col items-center justify-center text-center gap-2'
                ):
                    ui.icon('book_online', size='36px').classes('text-slate-300')
                    ui.label('No Active Physical Book Loans').classes('text-sm font-bold text-slate-700')
                    ui.label(
                        f"You have no borrowed physical books. {'As a faculty member, you can borrow up to 10 books for 30 days.' if is_faculty else 'Students can borrow up to 3 books for 7 days.'} Browse the catalog to borrow physical copies."
                    ).classes('text-xs text-slate-500 max-w-md')
                    ui.button('Browse Catalog', icon='menu_book', on_click=lambda: ui.navigate.to('/books'))\
                        .props('flat rounded-xl size=sm color=indigo font-bold').classes('mt-1')
            else:
                with ui.element('div').classes('w-full grid grid-cols-1 md:grid-cols-2 gap-4'):
                    for loan in self.active_loans:
                        lid = loan.get("id") or loan.get("loan_id")
                        bid = loan.get("book_id", "")
                        b_title = loan.get("book_title", "Untitled Book")
                        b_author = loan.get("book_author", "Unknown Author")
                        days_rem = loan.get("days_remaining", 0)
                        is_overdue = loan.get("is_overdue", False)
                        renewals = loan.get("renewal_count", 0)
                        max_renewals = 2
                        can_renew = renewals < max_renewals and not is_overdue

                        borrow_dt = datetime.fromtimestamp(loan.get("borrow_date", 0)).strftime("%b %d, %Y") if loan.get("borrow_date") else "N/A"
                        due_dt = datetime.fromtimestamp(loan.get("due_date", 0)).strftime("%b %d, %Y") if loan.get("due_date") else "N/A"

                        with ui.card().classes('p-4 rounded-2xl border border-slate-200 bg-white shadow-2xs hover:shadow-md transition-shadow gap-3 flex flex-col justify-between'):
                            with ui.row().classes('w-full items-start gap-3'):
                                with ui.element('div').classes('w-12 h-16 rounded-xl bg-slate-100 border border-slate-200 flex items-center justify-center shrink-0 overflow-hidden'):
                                    if loan.get("book_cover") and not str(loan.get("book_cover")).endswith(('default_cover.svg', 'default_cover.png')):
                                        ui.image(loan["book_cover"]).classes('w-full h-full object-cover')
                                    else:
                                        ui.icon('book', size='24px').classes('text-slate-600')

                                with ui.column().classes('gap-1 flex-1 min-w-0'):
                                    ui.label(b_title).classes('text-sm font-black text-slate-900 truncate leading-snug cursor-pointer hover:text-indigo-600')\
                                        .on('click', lambda bid=bid: ui.navigate.to(f"/books/{bid}"))
                                    ui.label(f"by {b_author}").classes('text-xs text-slate-500 truncate')
                                    with ui.element('span').classes('text-xs font-mono font-bold text-slate-500 bg-slate-100 border border-slate-200 px-1.5 py-0.5 rounded w-fit'):
                                        ui.label(loan.get("loan_id", "LN-00000"))

                            # Dates & Status Badge
                            with ui.row().classes('w-full items-center justify-between pt-1 border-t border-slate-100 text-xs'):
                                with ui.column().classes('gap-0'):
                                    ui.label(f"Borrowed: {borrow_dt}").classes('text-xs text-slate-600')
                                    ui.label(f"Due: {due_dt}").classes('text-xs font-bold text-slate-700')

                                if is_overdue:
                                    with ui.element('div').classes('px-2.5 py-1 rounded-lg bg-red-50 border border-red-200 text-red-700 font-black text-xs flex items-center gap-1'):
                                        ui.icon('warning', size='14px')
                                        ui.label(f"OVERDUE ({abs(days_rem)}d late)")
                                elif days_rem <= 3:
                                    with ui.element('div').classes('px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 text-amber-700 font-black text-xs flex items-center gap-1'):
                                        ui.icon('hourglass_top', size='14px')
                                        ui.label(f"DUE IN {days_rem} DAYS")
                                else:
                                    with ui.element('div').classes('px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 font-black text-xs flex items-center gap-1'):
                                        ui.icon('schedule', size='14px')
                                        ui.label(f"{days_rem} DAYS LEFT")

                            # Actions Row
                            with ui.row().classes('w-full items-center justify-between pt-1 border-t border-slate-100'):
                                ui.label(f"Renewals: {renewals} / {max_renewals}").classes('text-xs text-slate-600 font-medium')

                                async def handle_renew(target_id=lid):
                                    ext_days = 15 if is_faculty else 7
                                    uid = app.storage.user.get('user_id')
                                    res = await mongo_db.renew_loan(
                                        target_id,
                                        extension_days=ext_days,
                                        user_id=str(uid) if uid else None,
                                    )
                                    if res.get("success"):
                                        ui.notify(f"Loan extended by {ext_days} days!", type='positive')
                                        await self.load_data()
                                    else:
                                        ui.notify(res.get("error", "Failed to renew loan."), type='negative')

                                if can_renew:
                                    ui.button(
                                        f"Renew (+{15 if is_faculty else 7}d)",
                                        icon='autorenew',
                                        on_click=lambda tid=lid: handle_renew(tid)
                                    ).props('outline rounded-xl size=xs color=indigo font-bold')
                                else:
                                    ui.button('Max Renewals' if renewals >= max_renewals else 'Overdue', icon='block')\
                                        .props('flat rounded-xl size=xs color=grey font-bold').disable()

    def build_ui(self):
        drawer = sidebar()
        header(drawer_reference=drawer)
        with ui.column().classes(
            'libre-handheld-page w-full min-h-fit pt-[calc(4.5rem+env(safe-area-inset-top,0px))] md:pt-24 px-3 sm:px-6 md:px-8 max-w-5xl mx-auto'
        ):
            self.render_content()


async def profile_page():
    app.storage.client['page_path'] = '/profile'
    page = UserProfile()
    page.build_ui()
    await page.load_data()
