from nicegui import ui, app
import re
import logging
import json
from urllib.parse import urlencode

from core.auth import (
    AuthError,
    SignupForm,
    register_student,
    reset_password_with_code,
    sign_in,
)
from core.auth.entry_gate import GRANT_KEY, safe_next_path
from core.auth.jwt_handler import clear_user_session
from core.auth.passwords import COMMON_PASSWORDS, MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH, validate_password
from core.auth.rate_limit import extract_client_ip
from core.database.repositories.user_repository import (
    format_and_clean_user_id,
    is_attempted_institutional_id,
    validate_user_id,
)

logger = logging.getLogger("AUTH_PAGE")

BTN_STYLE = (
    'w-full min-h-[44px] py-3 rounded-xl bg-indigo-600 hover:bg-indigo-700 '
    'text-white font-bold text-base shadow-lg shadow-indigo-500/20 '
    'active:scale-[0.99] transition-all'
)
INPUT_CLASSES = 'w-full mb-2 text-base'


def _auto_format_institutional_id(raw: str) -> str:
    """Insert the YY- hyphen automatically when the user types numeric digits (Postel's law)."""
    cleaned = (raw or '').strip()
    digits = re.sub(r'[^0-9]', '', cleaned)
    if cleaned and all(ch.isdigit() or ch == '-' for ch in cleaned):
        if len(digits) > 2:
            return f"{digits[:2]}-{digits[2:7]}"
        return digits
    return cleaned


def _password_strength(pwd: str) -> tuple[str, str, float]:
    """Return (label, tailwind_color_class, progress_0_to_1) for live password feedback."""
    if not pwd:
        return "Enter at least 8 characters", "text-slate-600", 0.0
    byte_len = len(pwd.encode('utf-8'))
    if byte_len > MAX_PASSWORD_BYTES:
        return f"Too long ({byte_len}/{MAX_PASSWORD_BYTES} bytes max)", "text-red-600", 1.0
    if len(pwd) < MIN_PASSWORD_LENGTH:
        return f"Too short ({len(pwd)}/{MIN_PASSWORD_LENGTH} characters)", "text-amber-700", len(pwd) / MIN_PASSWORD_LENGTH * 0.4
    if pwd.lower() in COMMON_PASSWORDS:
        return "Too common — choose a more unique passphrase", "text-red-600", 0.25
    score = 1
    if len(pwd) >= 12:
        score += 1
    if any(c.isdigit() for c in pwd) and any(c.isalpha() for c in pwd):
        score += 1
    if any(not c.isalnum() for c in pwd) or (any(c.isupper() for c in pwd) and any(c.islower() for c in pwd)):
        score += 1
    if score >= 4:
        return "Strong passphrase", "text-emerald-700", 1.0
    if score == 3:
        return "Good password", "text-indigo-700", 0.75
    return "Acceptable — adding length or variety makes it stronger", "text-amber-700", 0.55


def _set_field_error(field, error_label, message: str = "") -> None:
    if message:
        field.props('error')
        error_label.text = message
        error_label.set_visibility(True)
    else:
        field.props(remove='error')
        error_label.text = ''
        error_label.set_visibility(False)


def create_password_toggle(input_field):
    """Adds an accessible eye icon button to show/hide password."""
    with input_field.add_slot('append'):
        toggle_btn = ui.button(icon='visibility_off').props('aria-label="Visibility off"').props(
            'flat round dense aria-label="Show password"'
        ).classes('text-slate-600 hover:text-indigo-600 min-w-[44px] min-h-[44px]')

        def toggle():
            current_type = input_field._props.get('type', 'password')
            if current_type == 'password':
                input_field._props['type'] = 'text'
                toggle_btn._props['icon'] = 'visibility'
                toggle_btn._props['aria-label'] = 'Hide password'
            else:
                input_field._props['type'] = 'password'
                toggle_btn._props['icon'] = 'visibility_off'
                toggle_btn._props['aria-label'] = 'Show password'
            input_field.update()
            toggle_btn.update()

        toggle_btn.on_click(toggle)


def _open_reset_code_dialog(prefill_identifier: str = ""):
    with ui.dialog() as dlg, ui.card().classes('w-[calc(100vw-2rem)] max-w-md p-6 rounded-3xl bg-white border border-slate-200 shadow-2xl'):
        with ui.row().classes('w-full items-center justify-between mb-3'):
            ui.label('Reset Password with Staff Code').classes('text-lg font-extrabold text-slate-900')
            ui.button(icon='close', on_click=dlg.close).props('flat round dense aria-label="Close reset dialog"').classes('min-w-[44px] min-h-[44px] text-slate-600')

        ui.label('Ask a Librarian or Administrator for a one-time reset code, then choose a new password below.').classes('text-sm text-slate-600 mb-3 leading-snug')

        r_ident = ui.input(label='Institutional ID, Username, or Email', value=prefill_identifier).props('rounded outlined stack-label dense autocomplete="username"').classes('w-full mb-2')
        r_code = ui.input(label='One-Time Reset Code (e.g. RST-A1B2C3D4)').props('rounded outlined stack-label dense autocomplete="one-time-code"').classes('w-full mb-2')
        r_new = ui.input(label='New Password (min 8 characters)', password=True).props('rounded outlined stack-label dense autocomplete="new-password"').classes('w-full mb-2')
        create_password_toggle(r_new)
        r_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2').props('role="alert" aria-live="polite"')
        r_err.set_visibility(False)

        async def submit_reset():
            r_err.set_visibility(False)
            try:
                await reset_password_with_code(
                    (r_ident.value or '').strip(),
                    (r_code.value or '').strip(),
                    r_new.value or '',
                )
                ui.notify('Password updated! You can now sign in with your new password.', type='positive', duration=5.0)
                dlg.close()
            except AuthError as exc:
                r_err.text = str(exc)
                r_err.set_visibility(True)

        with ui.row().classes('w-full justify-end gap-2 mt-2'):
            ui.button('Cancel', on_click=dlg.close).props('flat rounded-xl color=grey-8 no-caps').classes('min-h-[44px]')
            ui.button('Update Password', on_click=submit_reset).props('unelevated rounded-xl color=indigo no-caps').classes('min-h-[44px] font-bold')
    dlg.open()


async def login_page(next_path: str = '/'):
    next_path = safe_next_path(next_path)
    prefill_val = app.storage.user.pop('prefill_identifier', '')
    just_registered = app.storage.user.pop('signup_success', False)
    registered_role = app.storage.user.pop('signup_role', '')
    assigned_id_display = app.storage.user.pop('just_registered_id', '')

    with ui.column().classes('w-full min-h-[100dvh] items-center justify-center bg-slate-50 p-4 sm:p-8 overflow-y-auto'):
        with ui.card().classes('w-full max-w-[560px] p-6 sm:p-10 shadow-2xl border border-slate-200/90 bg-white rounded-3xl'):
            with ui.row().classes('w-full items-center gap-4 sm:gap-6 mb-6 flex-col sm:flex-row text-center sm:text-left'):
                ui.image('/static/Libre-Library_logo.svg').classes('w-32 sm:w-44 h-auto object-contain shrink-0').props('no-spinner alt="Libre-Library logo"')
                with ui.column().classes('gap-0.5 min-w-0 flex-1 justify-center items-center sm:items-start'):
                    ui.label('Welcome Back').classes('text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight leading-tight')
                    ui.label('Sign in with your Institutional ID (YY-NNNNN), Username, or Email').classes('text-sm text-slate-600 leading-snug')

            if just_registered:
                with ui.column().classes('w-full p-4 mb-5 rounded-2xl bg-emerald-50/95 border border-emerald-200 shadow-sm gap-1.5').props('role="status" aria-live="polite"'):
                    with ui.row().classes('items-center gap-2'):
                        ui.icon('celebration', size='24px').classes('text-emerald-600')
                        ui.label('Account Created Successfully!').classes('text-sm font-black text-emerald-950')
                    if assigned_id_display:
                        with ui.row().classes('items-center gap-2 py-1 px-3 rounded-xl bg-white border border-emerald-300 w-fit'):
                            ui.icon('badge', size='18px').classes('text-emerald-700')
                            ui.label('Your Registered Institutional ID:').classes('text-xs text-slate-700 font-semibold')
                            ui.label(assigned_id_display).classes('text-sm font-black text-emerald-700 tracking-wider font-mono')
                        ui.label('Your ID has been pre-filled below. Please enter your password to sign in.').classes('text-xs text-emerald-800')
                    else:
                        role_text = f"Your {registered_role.capitalize()} account" if registered_role else "Your account"
                        ui.label(f'{role_text} has been registered. Please sign in below with your password to continue.').classes('text-xs text-emerald-800 leading-snug')

            form_error = ui.label('').classes('w-full p-3 mb-3 rounded-xl bg-red-50 border border-red-200 text-sm font-semibold text-red-700').props('role="alert" aria-live="polite"')
            form_error.set_visibility(False)

            identifier = ui.input(
                label='Institutional ID, Username, or Email',
                placeholder='e.g. 23-00125, username, or email@nemsu.edu.ph',
                value=prefill_val,
            ).classes(INPUT_CLASSES).props(
                'rounded outlined stack-label dense autocomplete="username" autocapitalize="none" spellcheck="false" aria-describedby="login-id-err"'
            )
            with identifier.add_slot('prepend'):
                ui.icon('badge').classes('text-indigo-600')
            id_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="login-id-err" role="alert"')
            id_err.set_visibility(False)

            def _on_identifier_change(e):
                formatted = _auto_format_institutional_id(e.value or '')
                if formatted != (e.value or ''):
                    identifier.value = formatted
                _set_field_error(identifier, id_err, '')
                form_error.set_visibility(False)

            identifier.on_value_change(_on_identifier_change)

            pwd = ui.input(
                label='Password',
                placeholder='Enter your password',
                password=True,
            ).classes('w-full mb-1').props(
                'rounded outlined stack-label dense autocomplete="current-password" aria-describedby="login-pwd-err"'
            )
            with pwd.add_slot('prepend'):
                ui.icon('lock').classes('text-indigo-600')
            create_password_toggle(pwd)
            pwd_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="login-pwd-err" role="alert"')
            pwd_err.set_visibility(False)
            pwd.on_value_change(lambda _e: (_set_field_error(pwd, pwd_err, ''), form_error.set_visibility(False)))

            with ui.row().classes('w-full items-center justify-between mb-4 mt-1 flex-wrap gap-2'):
                shared_device = ui.checkbox('This is a shared computer').classes('text-sm text-slate-700 font-medium')
                shared_device.tooltip('Signs you out immediately on page reload or opening a new tab (recommended on lab PCs).')
                ui.button(
                    'Reset with staff code',
                    on_click=lambda: _open_reset_code_dialog((identifier.value or '').strip()),
                ).props('flat dense no-caps color=indigo').classes('text-xs font-semibold min-h-[44px]')

            if prefill_val:
                ui.timer(0.1, lambda: pwd.run_method('focus'), once=True)

            login_btn = None

            async def try_login():
                _set_field_error(identifier, id_err, '')
                _set_field_error(pwd, pwd_err, '')
                form_error.set_visibility(False)

                raw_id = (identifier.value or '').strip()
                clean_id = _auto_format_institutional_id(raw_id) if is_attempted_institutional_id(raw_id) else raw_id
                if clean_id != raw_id:
                    identifier.value = clean_id
                raw_pwd = pwd.value or ''

                has_error = False
                if not clean_id:
                    _set_field_error(identifier, id_err, 'Please enter your Institutional ID, username, or email.')
                    has_error = True
                elif is_attempted_institutional_id(clean_id) and not validate_user_id(clean_id):
                    _set_field_error(identifier, id_err, 'Institutional IDs must be 7 digits in YY-NNNNN format (e.g. 23-00125).')
                    has_error = True
                if not raw_pwd:
                    _set_field_error(pwd, pwd_err, 'Please enter your password.')
                    has_error = True
                if has_error:
                    return

                if login_btn:
                    login_btn.props('loading')

                try:
                    req = getattr(getattr(ui.context, 'client', None), 'request', None)
                    client_ip = extract_client_ip(req)
                    matched_user, grant = await sign_in(
                        clean_id,
                        raw_pwd,
                        shared_device=bool(shared_device.value),
                        client_ip=client_ip,
                    )
                    await ui.run_javascript(
                        f"sessionStorage.setItem('{GRANT_KEY}', {json.dumps(grant)})", timeout=5,
                    )
                    ui.notify(f"Welcome back, {matched_user.get('name') or matched_user.get('username', 'User')}!", type='positive')
                    ui.navigate.to(next_path)
                except AuthError as auth_err:
                    form_error.text = str(auth_err)
                    form_error.set_visibility(True)
                except Exception as err:
                    clear_user_session()
                    logger.error(f"Sign in error: {err}")
                    form_error.text = 'Invalid credentials. Please verify your identifier and password.'
                    form_error.set_visibility(True)
                finally:
                    if login_btn:
                        login_btn.props(remove='loading')

            identifier.on('keydown.enter', try_login)
            pwd.on('keydown.enter', try_login)

            login_btn = ui.button('Sign In', on_click=try_login).classes(BTN_STYLE)

            with ui.row().classes('w-full justify-center items-center mt-6 gap-1 text-sm'):
                ui.label("Don't have an account?").classes('text-slate-600')
                ui.link('Create Account', '/signup?' + urlencode({'next': next_path})).classes('text-indigo-600 font-bold hover:underline')


async def signup_page(next_path: str = '/'):
    next_path = safe_next_path(next_path)
    step_state = {'step': 1}

    with ui.column().classes('w-full min-h-[100dvh] items-center justify-center bg-slate-50 p-4 sm:p-8 py-8 sm:py-12 overflow-y-auto'):
        with ui.card().classes('w-full max-w-[620px] p-6 sm:p-10 shadow-2xl border border-slate-200/90 bg-white rounded-3xl'):
            with ui.row().classes('w-full items-center gap-4 sm:gap-6 mb-5 flex-col sm:flex-row text-center sm:text-left'):
                ui.image('/static/Libre-Library_logo.svg').classes('w-32 sm:w-44 h-auto object-contain shrink-0').props('no-spinner alt="Libre-Library logo"')
                with ui.column().classes('gap-0.5 min-w-0 flex-1 justify-center items-center sm:items-start'):
                    ui.label('Create Student Account').classes('text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight leading-tight')
                    ui.label('Faculty and library staff accounts are provisioned by an administrator.').classes('text-sm text-slate-600 leading-snug')

            # Step indicator (Miller's law / progressive disclosure: 2 clear chunks)
            with ui.row().classes('w-full items-center gap-2 mb-5'):
                step1_pill = ui.label('1. Account Credentials').classes('text-xs font-bold px-3 py-1.5 rounded-full bg-indigo-600 text-white')
                ui.icon('chevron_right', size='18px').classes('text-slate-500')
                step2_pill = ui.label('2. Program Details').classes('text-xs font-bold px-3 py-1.5 rounded-full bg-slate-100 text-slate-600')

            form_error = ui.label('').classes('w-full p-3 mb-3 rounded-xl bg-red-50 border border-red-200 text-sm font-semibold text-red-700').props('role="alert" aria-live="polite"')
            form_error.set_visibility(False)

            # --- STEP 1: Account Details ---
            step1_box = ui.column().classes('w-full gap-1')
            with step1_box:
                fullname = ui.input(label='Full Legal Name *', placeholder='e.g. Maria Clara Santos').classes(INPUT_CLASSES).props('rounded outlined stack-label dense autocomplete="name" aria-describedby="su-name-err"')
                with fullname.add_slot('prepend'):
                    ui.icon('person').classes('text-indigo-600')
                name_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-name-err" role="alert"')
                name_err.set_visibility(False)

                institutional_id_input = ui.input(
                    label='Registered Institutional ID *',
                    placeholder='23-00125 (7 digits, hyphen added automatically)',
                ).classes('w-full text-base').props(
                    'rounded outlined stack-label dense inputmode="numeric" autocomplete="off" aria-describedby="su-id-err"'
                )
                with institutional_id_input.add_slot('prepend'):
                    ui.icon('badge').classes('text-indigo-600')
                ui.label('Format: 2-digit year + 5-digit student number (e.g. 23-00125).').classes('text-xs text-slate-600 px-1 mb-1')
                id_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-id-err" role="alert"')
                id_err.set_visibility(False)

                def _on_signup_id_change(e):
                    formatted = _auto_format_institutional_id(e.value or '')
                    if formatted != (e.value or ''):
                        institutional_id_input.value = formatted
                    _set_field_error(institutional_id_input, id_err, '')

                institutional_id_input.on_value_change(_on_signup_id_change)

                username = ui.input(label='Username *', placeholder='At least 3 characters (no hyphens)').classes(INPUT_CLASSES).props('rounded outlined stack-label dense autocomplete="username" autocapitalize="none" spellcheck="false" aria-describedby="su-user-err"')
                with username.add_slot('prepend'):
                    ui.icon('person_outline').classes('text-indigo-600')
                user_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-user-err" role="alert"')
                user_err.set_visibility(False)

                email = ui.input(label='Institutional Email Address *', placeholder='you@nemsu.edu.ph').classes(INPUT_CLASSES).props('rounded outlined stack-label dense autocomplete="email" autocapitalize="none" spellcheck="false" aria-describedby="su-email-err"')
                with email.add_slot('prepend'):
                    ui.icon('alternate_email').classes('text-indigo-600')
                email_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-email-err" role="alert"')
                email_err.set_visibility(False)

                pwd = ui.input(label='Password (min 8 characters) *', placeholder='Use a memorable passphrase (8–72 bytes)', password=True).classes('w-full mb-1 text-base').props('rounded outlined stack-label dense autocomplete="new-password" aria-describedby="su-pwd-err"')
                with pwd.add_slot('prepend'):
                    ui.icon('lock_outline').classes('text-indigo-600')
                create_password_toggle(pwd)
                strength_bar = ui.linear_progress(value=0.0, show_value=False).classes('w-full h-1.5 rounded-full').props('color=indigo')
                strength_hint = ui.label('At least 8 characters, max 72 bytes, not a common password.').classes('text-xs text-slate-600 mb-1 px-1')
                pwd_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-pwd-err" role="alert"')
                pwd_err.set_visibility(False)

                def _on_pwd_change(e):
                    val = e.value or ''
                    label, color_cls, prog = _password_strength(val)
                    strength_bar.value = prog
                    strength_hint.text = label
                    strength_hint.classes(replace=f'text-xs font-medium mb-1 px-1 {color_cls}')
                    _set_field_error(pwd, pwd_err, '')

                pwd.on_value_change(_on_pwd_change)

                confirm_pwd = ui.input(label='Confirm Password *', placeholder='Re-enter your password', password=True).classes(INPUT_CLASSES).props('rounded outlined stack-label dense autocomplete="new-password" aria-describedby="su-confirm-err"')
                with confirm_pwd.add_slot('prepend'):
                    ui.icon('lock_reset').classes('text-indigo-600')
                create_password_toggle(confirm_pwd)
                confirm_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-confirm-err" role="alert"')
                confirm_err.set_visibility(False)

            # --- STEP 2: Program Details ---
            step2_box = ui.column().classes('w-full gap-3')
            step2_box.set_visibility(False)
            role_inputs = {}
            with step2_box:
                summary_banner = ui.label('').classes('w-full p-3 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-700 font-medium')
                with ui.row().classes('w-full gap-3 flex-wrap sm:flex-nowrap mb-2'):
                    role_inputs['program'] = ui.select(
                        ["BSCS", "BSIT", "BSED", "BEED", "BSBA", "BSHM", "Crim", "Nursing", "GENERAL"],
                        value='BSCS', label='Program / Course *'
                    ).props('rounded outlined stack-label dense options-dense').classes('flex-1 min-w-[180px]')

                    role_inputs['year_level'] = ui.select(
                        ["1st Year", "2nd Year", "3rd Year", "4th Year", "Graduate"],
                        value='1st Year', label='Year Level *'
                    ).props('rounded outlined stack-label dense options-dense').classes('w-full sm:w-40')

            def _validate_step1() -> bool:
                for fld, lbl in (
                    (fullname, name_err),
                    (institutional_id_input, id_err),
                    (username, user_err),
                    (email, email_err),
                    (pwd, pwd_err),
                    (confirm_pwd, confirm_err),
                ):
                    _set_field_error(fld, lbl, '')
                form_error.set_visibility(False)

                ok = True
                if not (fullname.value or '').strip():
                    _set_field_error(fullname, name_err, 'Full name is required.')
                    ok = False

                raw_inst_id = (institutional_id_input.value or '').strip()
                if not raw_inst_id:
                    _set_field_error(institutional_id_input, id_err, 'Institutional ID is required.')
                    ok = False
                else:
                    try:
                        institutional_id_input.value = format_and_clean_user_id(raw_inst_id)
                    except ValueError as err:
                        _set_field_error(institutional_id_input, id_err, str(err))
                        ok = False

                clean_u = (username.value or '').strip()
                if len(clean_u) < 3:
                    _set_field_error(username, user_err, 'Username must be at least 3 characters.')
                    ok = False
                elif "-" in clean_u or clean_u.isdigit():
                    _set_field_error(username, user_err, 'Usernames cannot contain hyphens or be numbers only.')
                    ok = False

                clean_e = (email.value or '').strip().lower()
                if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean_e):
                    _set_field_error(email, email_err, 'Please enter a valid email address.')
                    ok = False

                raw_p = pwd.value or ''
                try:
                    validate_password(raw_p)
                except ValueError as err:
                    _set_field_error(pwd, pwd_err, str(err))
                    ok = False

                if raw_p != (confirm_pwd.value or ''):
                    _set_field_error(confirm_pwd, confirm_err, 'Passwords do not match.')
                    ok = False
                return ok

            def _set_step(target: int):
                step_state['step'] = target
                step1_box.set_visibility(target == 1)
                step2_box.set_visibility(target == 2)
                next_btn.set_visibility(target == 1)
                step2_actions.set_visibility(target == 2)
                if target == 1:
                    step1_pill.classes(replace='text-xs font-bold px-3 py-1.5 rounded-full bg-indigo-600 text-white')
                    step2_pill.classes(replace='text-xs font-bold px-3 py-1.5 rounded-full bg-slate-100 text-slate-600')
                else:
                    step1_pill.classes(replace='text-xs font-bold px-3 py-1.5 rounded-full bg-emerald-100 text-emerald-800')
                    step2_pill.classes(replace='text-xs font-bold px-3 py-1.5 rounded-full bg-indigo-600 text-white')
                    summary_banner.text = (
                        f"Registering {(fullname.value or '').strip()} "
                        f"({(institutional_id_input.value or '').strip()}) as a Student."
                    )

            def go_to_step2():
                if _validate_step1():
                    _set_step(2)

            signup_btn = None

            async def try_signup():
                if not _validate_step1():
                    _set_step(1)
                    return
                if signup_btn:
                    signup_btn.props('loading')
                try:
                    form = SignupForm(
                        full_name=(fullname.value or '').strip(),
                        institutional_id=format_and_clean_user_id((institutional_id_input.value or '').strip()),
                        username=(username.value or '').strip(),
                        email=(email.value or '').strip().lower(),
                        password=pwd.value or '',
                        program=role_inputs['program'].value or 'BSCS',
                        year_level=role_inputs['year_level'].value or '1st Year',
                    )
                    created = await register_student(form)
                    assigned_id = created.get('institutional_id') or form.institutional_id
                    clear_user_session()
                    app.storage.user['prefill_identifier'] = assigned_id
                    app.storage.user['just_registered_id'] = assigned_id
                    app.storage.user['signup_success'] = True
                    app.storage.user['signup_role'] = 'student'
                    ui.notify(f"Account created successfully! Your Institutional ID is {assigned_id}.", type='positive', duration=6.0)
                    ui.navigate.to('/login?' + urlencode({'next': next_path}))
                except AuthError as err:
                    form_error.text = str(err)
                    form_error.set_visibility(True)
                    _set_step(1)
                except Exception as exc:
                    logger.error(f"Sign up unexpected error: {exc}")
                    form_error.text = "Registration failed. Please check your details and try again."
                    form_error.set_visibility(True)
                finally:
                    if signup_btn:
                        signup_btn.props(remove='loading')

            confirm_pwd.on('keydown.enter', go_to_step2)
            next_btn = ui.button('Continue to Program Details', icon='arrow_forward', on_click=go_to_step2).classes(BTN_STYLE)

            with ui.row().classes('w-full gap-3') as step2_actions:
                ui.button('Back', icon='arrow_back', on_click=lambda: _set_step(1)).props('outline rounded-xl color=grey-8 no-caps').classes('min-h-[44px] font-bold px-5')
                signup_btn = ui.button('Create Account', icon='check', on_click=try_signup).classes(
                    'flex-1 min-h-[44px] py-3 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-base shadow-lg shadow-indigo-500/20'
                )
            step2_actions.set_visibility(False)

            with ui.row().classes('w-full justify-center items-center mt-6 gap-1 text-sm'):
                ui.label('Already have an account?').classes('text-slate-600')
                ui.link('Sign In', '/login?' + urlencode({'next': next_path})).classes('text-indigo-600 font-bold hover:underline')
