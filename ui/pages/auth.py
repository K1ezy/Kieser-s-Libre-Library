from nicegui import ui, app
import re
import logging
import json
import time
from urllib.parse import urlencode

from core.auth import (
    AuthError,
    SignupForm,
    register_student,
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
INPUT_CLASSES = 'w-full sm:mb-2 text-base'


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
    has_error = bool(message)
    current_error = bool(field._props.get('error'))
    if not has_error:
        if not current_error and not error_label.visible and not (error_label.text or ''):
            return
        field.props['error'] = False
        field.props(remove='aria-invalid')
        error_label.text = ''
        error_label.set_visibility(False)
        return
    if current_error and error_label.text == message and error_label.visible:
        return
    field.props['error'] = True
    field.props('aria-invalid=true')
    error_label.text = message
    error_label.set_visibility(True)


def _format_lockout_message(remaining_seconds: int) -> str:
    """Format a user-friendly lockout message for the remaining cooldown seconds."""
    remaining = max(0, int(remaining_seconds))
    if remaining <= 0:
        return "Cooldown finished. You can try signing in again."
    if remaining == 1:
        return "Too many failed sign-in attempts. Please wait 1 second and try again."
    if remaining < 60:
        return f"Too many failed sign-in attempts. Please wait {remaining} seconds and try again."
    mins, secs = divmod(remaining, 60)
    duration = f"{mins}m {secs:02d}s" if secs else f"{mins}m"
    return f"Too many failed sign-in attempts. Please wait {duration} and try again."


def _build_lockout_countdown_js(seconds: int, element_id: str = 'login-form-error') -> str:
    """Run a drift-free client-side countdown timer for login lockout (0 WebSocket traffic)."""
    secs = max(1, int(seconds))
    id_json = json.dumps(element_id)
    return (
        "(() => {"
        " if (window.__libreStopLockout) window.__libreStopLockout();"
        f" const targetId = {id_json};"
        f" const deadline = Date.now() + ({secs} * 1000);"
        " const fmt = (rem) => {"
        "   if (rem <= 0) return 'Cooldown finished. You can try signing in again.';"
        "   if (rem === 1) return 'Too many failed sign-in attempts. Please wait 1 second and try again.';"
        "   if (rem < 60) return 'Too many failed sign-in attempts. Please wait ' + rem + ' seconds and try again.';"
        "   const m = Math.floor(rem / 60); const s = rem % 60;"
        "   const dur = s ? (m + 'm ' + String(s).padStart(2, '0') + 's') : (m + 'm');"
        "   return 'Too many failed sign-in attempts. Please wait ' + dur + ' and try again.';"
        " };"
        " const stop = () => {"
        "   if (window.__libreLockoutTimer) { clearInterval(window.__libreLockoutTimer); window.__libreLockoutTimer = null; }"
        " };"
        " window.__libreStopLockout = stop;"
        " let lastRem = -1;"
        " const tick = () => {"
        "   const el = document.getElementById(targetId);"
        "   if (!el) { stop(); return; }"
        "   const rem = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));"
        "   if (rem === lastRem) return;"
        "   lastRem = rem;"
        "   el.textContent = fmt(rem);"
        "   if (rem > 0) {"
        "     el.classList.remove('bg-emerald-50', 'border-emerald-200', 'text-emerald-800');"
        "     el.classList.add('bg-red-50', 'border-red-200', 'text-red-700');"
        "     el.setAttribute('aria-live', 'off');"
        "   } else {"
        "     stop();"
        "     el.classList.remove('bg-red-50', 'border-red-200', 'text-red-700');"
        "     el.classList.add('bg-emerald-50', 'border-emerald-200', 'text-emerald-800');"
        "     el.setAttribute('aria-live', 'polite');"
        "   }"
        " };"
        " setTimeout(() => { tick(); if (Date.now() < deadline) { window.__libreLockoutTimer = setInterval(tick, 250); } }, 0);"
        "})()"
    )


def _bind_enter_submit(field, handler) -> None:
    """Flush Quasar QInput debounce synchronously before invoking Enter submit handler."""
    field.on(
        'keydown.enter',
        handler,
        js_handler='(e) => { if (e && e.target) e.target.dispatchEvent(new Event("change", { bubbles: true })); setTimeout(() => emit(), 0); }',
    )


def _build_institutional_id_guard_js(element_id: int) -> str:
    """Format the native signup field before Quasar's debounced model update."""
    return rf"""(() => {{
        const wrap = document.getElementById('c{element_id}');
        const inp = wrap?.tagName === 'INPUT' ? wrap : wrap?.querySelector('input');
        if (!inp || inp.dataset.libreIdGuardBound) return;
        inp.dataset.libreIdGuardBound = '1';
        let redispatching = false;

        inp.addEventListener('input', (event) => {{
            if (redispatching || event.isComposing) return;
            const raw = inp.value;
            const digits = raw.replace(/\D/g, '').slice(0, 7);
            const formatted = digits.length > 2 ? digits.slice(0, 2) + '-' + digits.slice(2) : digits;
            if (formatted === raw) return;

            const cursor = inp.selectionStart ?? raw.length;
            const digitIndex = Math.min(digits.length, raw.slice(0, cursor).replace(/\D/g, '').length);
            // Keep the caret on the appropriate side when a deletion crosses the separator.
            const afterSeparator = digitIndex === 2 && (raw[cursor - 1] === '-' || event.inputType === 'deleteContentForward');
            const caret = digitIndex + Number(digits.length > 2 && (digitIndex > 2 || afterSeparator));

            event.stopImmediatePropagation();
            inp.value = formatted;
            inp.setSelectionRange(caret, caret);
            redispatching = true;
            try {{
                inp.dispatchEvent(new Event('input', {{ bubbles: true }}));
            }} finally {{
                redispatching = false;
            }}
        }}, {{ capture: true }});
    }})()"""


def _build_password_strength_js(element_id: int) -> str:
    """Bind a pure client-side native DOM input listener (0 WebSocket traffic) for live password strength."""
    common_json = json.dumps(sorted(COMMON_PASSWORDS))
    return (
        f"(() => {{"
        f" const wrap = document.getElementById('c{element_id}');"
        f" const inp = wrap ? (wrap.tagName === 'INPUT' ? wrap : wrap.querySelector('input')) : null;"
        f" const bar = document.getElementById('su-pwd-bar');"
        f" const hint = document.getElementById('su-pwd-hint');"
        f" if (!inp || !bar || !hint || inp.dataset.librePwdBound) return;"
        f" inp.dataset.librePwdBound = '1';"
        f" const common = new Set({common_json});"
        f" const enc = new TextEncoder();"
        f" const update = () => {{"
        f"   const val = inp.value || '';"
        f"   const byteLen = enc.encode(val).length;"
        f"   let label = 'Enter at least {MIN_PASSWORD_LENGTH} characters';"
        f"   let textColor = '#475569'; let barColor = '#4f46e5'; let pct = 0;"
        f"   if (!val) {{ pct = 0; }}"
        f"   else if (byteLen > {MAX_PASSWORD_BYTES}) {{ label = 'Too long (' + byteLen + '/{MAX_PASSWORD_BYTES} bytes max)'; textColor = '#dc2626'; barColor = '#dc2626'; pct = 100; }}"
        f"   else if (val.length < {MIN_PASSWORD_LENGTH}) {{ label = 'Too short (' + val.length + '/{MIN_PASSWORD_LENGTH} characters)'; textColor = '#b45309'; barColor = '#d97706'; pct = Math.round((val.length / {MIN_PASSWORD_LENGTH}) * 40); }}"
        f"   else if (common.has(val.toLowerCase())) {{ label = 'Too common — choose a more unique passphrase'; textColor = '#dc2626'; barColor = '#dc2626'; pct = 25; }}"
        f"   else {{"
        f"     let score = 1;"
        f"     if (val.length >= 12) score += 1;"
        f"     if (/[0-9]/.test(val) && /[A-Za-z]/.test(val)) score += 1;"
        f"     if (/[^A-Za-z0-9]/.test(val) || (/[A-Z]/.test(val) && /[a-z]/.test(val))) score += 1;"
        f"     if (score >= 4) {{ label = 'Strong passphrase'; textColor = '#047857'; barColor = '#10b981'; pct = 100; }}"
        f"     else if (score === 3) {{ label = 'Good password'; textColor = '#4338ca'; barColor = '#4f46e5'; pct = 75; }}"
        f"     else {{ label = 'Acceptable — adding length or variety makes it stronger'; textColor = '#b45309'; barColor = '#d97706'; pct = 55; }}"
        f"   }}"
        f"   bar.style.width = pct + '%';"
        f"   bar.style.backgroundColor = barColor;"
        f"   hint.textContent = label;"
        f"   hint.style.color = textColor;"
        f" }};"
        f" inp.addEventListener('input', update, {{ passive: true }});"
        f"}})()"
    )


def create_password_toggle(input_field):
    """Adds an accessible eye icon button to show/hide password."""
    with input_field.add_slot('append'):
        toggle_btn = ui.button(icon='visibility_off').props(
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


def _render_auth_header(
    title: str,
    subtitle: str,
    *,
    eyebrow: str = 'Digital Library Portal',
    compact: bool = False,
) -> None:
    """Render a centered, theme-aware Libre-Library brand lockup harmonized with the auth message."""
    ui.element('div').classes('libre-auth-accent').props('aria-hidden="true"')

    header_spacing = (
        'w-full items-center text-center gap-1 sm:gap-2 pb-2.5 sm:pb-4 mb-1 sm:mb-2 border-b border-slate-100'
        if compact
        else 'w-full items-center text-center gap-2 sm:gap-2.5 pb-4 sm:pb-5 mb-2 sm:mb-3 border-b border-slate-100'
    )
    logo_size = (
        'w-[84px] sm:w-[116px] h-auto object-contain shrink-0'
        if compact
        else 'w-[116px] min-[360px]:w-[132px] sm:w-[156px] lg:w-[172px] h-auto object-contain shrink-0'
    )
    eyebrow_cls = (
        'hidden sm:inline-flex text-xs font-bold uppercase tracking-[0.14em] text-indigo-600 '
        'bg-indigo-50/90 border border-indigo-100 px-2.5 py-0.5 rounded-full'
        if compact
        else 'text-xs font-bold uppercase tracking-[0.14em] text-indigo-600 '
        'bg-indigo-50/90 border border-indigo-100 px-2.5 py-0.5 rounded-full'
    )
    title_cls = (
        'text-xl sm:text-[1.7rem] font-extrabold text-slate-900 tracking-tight leading-tight'
        if compact
        else 'text-2xl sm:text-3xl lg:text-[2rem] font-extrabold text-slate-900 tracking-tight leading-tight'
    )
    subtitle_cls = (
        'text-xs sm:text-sm text-slate-600 leading-snug max-w-[44ch]'
        if compact
        else 'text-sm sm:text-[0.95rem] text-slate-600 leading-snug max-w-[40ch]'
    )

    with ui.column().classes(header_spacing):
        ui.image('/static/Libre-Library_logo.svg').classes(f'{logo_size} libre-auth-logo-light').props(
            'no-spinner alt="Libre-Library"'
        )
        ui.image('/static/Libre-Library_logo_white.svg').classes(f'{logo_size} libre-auth-logo-dark').props(
            'no-spinner alt="Libre-Library"'
        )
        if eyebrow:
            ui.label(eyebrow).classes(eyebrow_cls)
        ui.label(title).classes(title_cls)
        ui.label(subtitle).classes(subtitle_cls)


async def login_page(next_path: str = '/'):
    next_path = safe_next_path(next_path)
    prefill_val = app.storage.user.pop('prefill_identifier', '')
    just_registered = app.storage.user.pop('signup_success', False)
    registered_role = app.storage.user.pop('signup_role', '')
    assigned_id_display = app.storage.user.pop('just_registered_id', '')

    with ui.column().classes(
        'w-full min-h-[100svh] items-center justify-center bg-slate-50 '
        'px-3 py-5 min-[360px]:px-4 sm:p-8 libre-auth-page libre-auth-login'
    ):
        with ui.card().classes(
            'w-full my-auto max-w-[580px] lg:max-w-[620px] p-5 min-[360px]:p-6 sm:p-10 lg:p-12 '
            'gap-3 min-[360px]:gap-3.5 sm:gap-4 shadow-lg sm:shadow-2xl '
            'border border-slate-200/90 bg-white rounded-3xl libre-auth-card'
        ):
            _render_auth_header(
                'Welcome Back',
                'Sign in with your Institutional ID (YY-NNNNN), username, or email to continue reading.',
                eyebrow='Digital Library Portal',
                compact=False,
            )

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

            form_error = ui.label('').classes('w-full p-3 mb-3 rounded-xl bg-red-50 border border-red-200 text-sm font-semibold text-red-700').props('id="login-form-error" role="alert" aria-live="polite"')
            form_error.set_visibility(False)
            lockout_state = {'until': 0.0}

            def _reset_error_banner_style():
                form_error.classes(
                    replace='w-full p-3 mb-3 rounded-xl bg-red-50 border border-red-200 text-sm font-semibold text-red-700'
                )

            def _stop_lockout_countdown():
                lockout_state['until'] = 0.0
                ui.run_javascript('window.__libreStopLockout && window.__libreStopLockout()')

            identifier = ui.input(
                label='Institutional ID, Username, or Email',
                placeholder='e.g. 23-00125, username, or email@nemsu.edu.ph',
                value=prefill_val,
            ).classes(INPUT_CLASSES).props(
                'rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="next" autocomplete="username" autocapitalize="none" spellcheck="false" aria-describedby="login-id-err"'
            )
            with identifier.add_slot('prepend'):
                ui.icon('badge').classes('text-indigo-600')
            id_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="login-id-err" role="alert"')
            id_err.set_visibility(False)

            def _on_identifier_blur():
                raw = identifier.value or ''
                formatted = _auto_format_institutional_id(raw)
                if formatted != raw:
                    identifier.value = formatted
                _set_field_error(identifier, id_err, '')
                if form_error.visible and time.monotonic() >= lockout_state['until']:
                    form_error.set_visibility(False)

            identifier.on('blur', _on_identifier_blur)

            pwd = ui.input(
                label='Password',
                placeholder='Enter your password',
                password=True,
            ).classes('w-full mb-1 text-base').props(
                'rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="go" autocomplete="current-password" aria-describedby="login-pwd-err"'
            )
            with pwd.add_slot('prepend'):
                ui.icon('lock').classes('text-indigo-600')
            create_password_toggle(pwd)
            pwd_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="login-pwd-err" role="alert"')
            pwd_err.set_visibility(False)

            def _on_login_pwd_blur():
                _set_field_error(pwd, pwd_err, '')
                if form_error.visible and time.monotonic() >= lockout_state['until']:
                    form_error.set_visibility(False)

            pwd.on('blur', _on_login_pwd_blur)

            if prefill_val:
                ui.timer(0.1, lambda: pwd.run_method('focus'), once=True)

            login_btn = None

            async def try_login():
                _set_field_error(identifier, id_err, '')
                _set_field_error(pwd, pwd_err, '')
                _stop_lockout_countdown()
                _reset_error_banner_style()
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
                        client_ip=client_ip,
                    )
                    await ui.run_javascript(
                        f"sessionStorage.setItem('{GRANT_KEY}', {json.dumps(grant)})", timeout=5,
                    )
                    ui.notify(f"Welcome back, {matched_user.get('name') or matched_user.get('username', 'User')}!", type='positive')
                    ui.navigate.to(next_path)
                except AuthError as auth_err:
                    _reset_error_banner_style()
                    retry_after = getattr(auth_err, 'retry_after', None)
                    if retry_after and retry_after > 0:
                        lockout_state['until'] = time.monotonic() + retry_after
                        form_error.text = _format_lockout_message(retry_after)
                        form_error.set_visibility(True)
                        ui.run_javascript(_build_lockout_countdown_js(retry_after))
                    else:
                        lockout_state['until'] = 0.0
                        form_error.text = str(auth_err)
                        form_error.set_visibility(True)
                except Exception as err:
                    clear_user_session()
                    logger.error(f"Sign in error: {err}")
                    lockout_state['until'] = 0.0
                    _reset_error_banner_style()
                    form_error.text = 'Invalid credentials. Please verify your identifier and password.'
                    form_error.set_visibility(True)
                finally:
                    if login_btn:
                        login_btn.props(remove='loading')

            _bind_enter_submit(identifier, try_login)
            _bind_enter_submit(pwd, try_login)

            login_btn = ui.button('Sign In', on_click=try_login).classes(BTN_STYLE).classes('min-h-[48px]', remove='min-h-[44px]')

            with ui.row().classes('w-full justify-center items-center mt-6 gap-1 text-sm'):
                ui.label("Don't have an account?").classes('text-slate-600')
                ui.link('Create Account', '/signup?' + urlencode({'next': next_path})).classes('text-indigo-600 font-bold hover:underline')


async def signup_page(next_path: str = '/'):
    next_path = safe_next_path(next_path)
    step_state = {'step': 1}

    with ui.column().classes('w-full min-h-[100svh] items-center justify-start sm:justify-center bg-slate-50 p-3 pb-24 sm:p-8 sm:py-12 libre-auth-page'):
        with ui.card().classes('w-full max-w-[580px] lg:max-w-[620px] p-4 sm:p-10 gap-2 sm:gap-4 shadow-lg sm:shadow-2xl border border-slate-200/90 bg-white rounded-3xl libre-auth-card'):
            _render_auth_header(
                'Create Student Account',
                'Set up your student library pass. Faculty and staff accounts are provisioned by an administrator.',
                eyebrow='Digital Library Portal',
                compact=True,
            )

            # Step indicator (Miller's law / progressive disclosure: 2 clear chunks)
            with ui.row().classes('w-full items-center gap-2 sm:mb-5'):
                step1_pill = ui.label('1. Account').props('aria-current=step').classes('text-xs font-bold px-3 py-1.5 rounded-full bg-indigo-600 text-white')
                step2_pill = ui.label('2. Program details').classes('text-xs font-bold px-3 py-1.5 rounded-full bg-slate-100 text-slate-600')

            form_error = ui.label('').classes('w-full p-3 mb-3 rounded-xl bg-red-50 border border-red-200 text-sm font-semibold text-red-700').props('role="alert" aria-live="polite"')
            form_error.set_visibility(False)

            # --- STEP 1: Account Details ---
            step1_box = ui.column().classes('w-full gap-1')
            with step1_box:
                fullname = ui.input(label='Full Legal Name *', placeholder='e.g. Maria Clara Santos').classes(INPUT_CLASSES).props('rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="next" autocomplete="name" aria-describedby="su-name-err"')
                with fullname.add_slot('prepend'):
                    ui.icon('person').classes('text-indigo-600')
                name_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-name-err" role="alert"')
                name_err.set_visibility(False)
                fullname.on('blur', lambda: _set_field_error(fullname, name_err, ''))

                institutional_id_input = ui.input(
                    label='Registered Institutional ID *',
                    placeholder='e.g. 23-00125',
                ).classes('w-full text-base').props(
                    'rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="next" '
                    'inputmode="numeric" autocomplete="off" aria-describedby="su-id-err" maxlength="8"'
                )
                with institutional_id_input.add_slot('prepend'):
                    ui.icon('badge').classes('text-indigo-600')
                ui.label('Enter 2 digits for the year and 5 for the student number.').classes('text-xs text-slate-600 px-1 mb-1')
                id_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-id-err" role="alert"')
                id_err.set_visibility(False)

                def _on_signup_id_blur():
                    raw = institutional_id_input.value or ''
                    formatted = _auto_format_institutional_id(re.sub(r'[^0-9]', '', raw))
                    if formatted != raw:
                        institutional_id_input.value = formatted
                    _set_field_error(institutional_id_input, id_err, '')

                ui.timer(0.05, lambda: ui.run_javascript(_build_institutional_id_guard_js(institutional_id_input.id)), once=True)
                institutional_id_input.on('blur', _on_signup_id_blur)

                username = ui.input(label='Username *', placeholder='At least 3 characters (no hyphens)').classes(INPUT_CLASSES).props('rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="next" autocomplete="username" autocapitalize="none" spellcheck="false" aria-describedby="su-user-err"')
                with username.add_slot('prepend'):
                    ui.icon('person_outline').classes('text-indigo-600')
                user_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-user-err" role="alert"')
                user_err.set_visibility(False)
                username.on('blur', lambda: _set_field_error(username, user_err, ''))

                email = ui.input(label='Institutional Email Address *', placeholder='you@nemsu.edu.ph').classes(INPUT_CLASSES).props('rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="next" autocomplete="email" autocapitalize="none" spellcheck="false" aria-describedby="su-email-err"')
                with email.add_slot('prepend'):
                    ui.icon('alternate_email').classes('text-indigo-600')
                email_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-email-err" role="alert"')
                email_err.set_visibility(False)
                email.on('blur', lambda: _set_field_error(email, email_err, ''))

                pwd = ui.input(label='Password (min 8 characters) *', placeholder='Use a memorable passphrase (8–72 bytes)', password=True).classes('w-full mb-1 text-base').props('rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="next" autocomplete="new-password" aria-describedby="su-pwd-err"')
                with pwd.add_slot('prepend'):
                    ui.icon('lock_outline').classes('text-indigo-600')
                create_password_toggle(pwd)
                with ui.element('div').classes('w-full h-1.5 rounded-full bg-slate-200 overflow-hidden'):
                    ui.element('div').props('id="su-pwd-bar"').classes('h-full rounded-full transition-all duration-150').style('width: 0%; background-color: #4f46e5;')
                ui.label('At least 8 characters, max 72 bytes, not a common password.').props('id="su-pwd-hint"').classes('text-xs font-medium text-slate-600 mb-1 px-1')
                pwd_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-pwd-err" role="alert"')
                pwd_err.set_visibility(False)

                ui.timer(0.05, lambda: ui.run_javascript(_build_password_strength_js(pwd.id)), once=True)
                pwd.on('blur', lambda: _set_field_error(pwd, pwd_err, ''))

                confirm_pwd = ui.input(label='Confirm Password *', placeholder='Re-enter your password', password=True).classes(INPUT_CLASSES).props('rounded outlined stack-label dense debounce="200" input-class="text-base" enterkeyhint="done" autocomplete="new-password" aria-describedby="su-confirm-err"')
                with confirm_pwd.add_slot('prepend'):
                    ui.icon('lock_reset').classes('text-indigo-600')
                create_password_toggle(confirm_pwd)
                confirm_err = ui.label('').classes('text-xs font-semibold text-red-600 mb-2 px-1').props('id="su-confirm-err" role="alert"')
                confirm_err.set_visibility(False)
                confirm_pwd.on('blur', lambda: _set_field_error(confirm_pwd, confirm_err, ''))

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
                    step1_pill.props('aria-current=step')
                    step2_pill.props(remove='aria-current')
                    step1_pill.classes(replace='text-xs font-bold px-3 py-1.5 rounded-full bg-indigo-600 text-white')
                    step2_pill.classes(replace='text-xs font-bold px-3 py-1.5 rounded-full bg-slate-100 text-slate-600')
                else:
                    step1_pill.props(remove='aria-current')
                    step2_pill.props('aria-current=step')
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

            _bind_enter_submit(confirm_pwd, go_to_step2)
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
