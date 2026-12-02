"""Unified Accessibility & Account Settings modal (keyboard shortcuts, theme, password, sessions)."""

from nicegui import app, context, ui
from core.auth.jwt_handler import clear_user_session, get_current_user_role
from ui.theme import get_theme_mode, toggle_theme_mode


def _get_initials(name_val: str, user_val: str) -> str:
    clean = (name_val or user_val or 'AD').strip()
    parts = clean.split()
    if len(parts) >= 2:
        return f'{parts[0][0]}{parts[1][0]}'.upper()
    return clean[:2].upper() if clean else 'AD'


def open_account_center_dialog() -> None:
    """Open the unified Accessibility, User Settings & Account Security modal."""
    from core.auth import AuthError, change_password, sign_out

    user_name = app.storage.user.get('username') or 'Account'
    full_name = app.storage.user.get('name') or user_name
    user_role = get_current_user_role()
    avatar_url = app.storage.user.get('avatar_url') or ''
    initials = _get_initials(full_name, user_name)

    with context.client.layout:
        dlg = ui.dialog().props('aria-modal="true" aria-label="Accessibility and Settings"')

    with dlg:
        with ui.card().classes(
            'libre-dialog-form surface-card w-full max-w-lg rounded-2xl border border-slate-200 '
            'shadow-2xl p-0 overflow-hidden flex flex-col max-h-[90dvh]'
        ).props('data-testid="account-center-dialog"'):
            # Header
            with ui.row().classes(
                'w-full items-center justify-between gap-3 px-5 py-4 border-b border-slate-200 shrink-0'
            ):
                with ui.row().classes('items-center gap-2.5 min-w-0'):
                    with ui.element('div').classes(
                        'w-9 h-9 rounded-xl bg-indigo-50 text-indigo-600 border border-indigo-100 '
                        'flex items-center justify-center shrink-0'
                    ):
                        ui.icon('accessibility_new', size='20px')
                    with ui.column().classes('gap-0 min-w-0'):
                        ui.label('Accessibility & Settings').classes('text-base font-black text-slate-900 leading-tight')
                        ui.label('Shortcuts, display, password & active sessions').classes('text-xs text-slate-600')

                ui.button(icon='close', on_click=dlg.close).props(
                    'flat round dense color=grey-7 aria-label="Close Accessibility dialog"'
                ).classes('min-w-[44px] min-h-[44px] shrink-0')

            # Scrollable body
            with ui.column().classes('w-full gap-4 p-5 overflow-y-auto flex-1'):
                # 1. Accessibility & User Preferences (Keyboard Shortcuts + Theme)
                with ui.column().classes(
                    'w-full gap-2.5 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center gap-2'):
                        ui.icon('tune', size='20px').classes('text-indigo-600')
                        with ui.column().classes('gap-0'):
                            ui.label('Accessibility & Preferences').classes('text-sm font-bold text-slate-900')
                            ui.label('Keyboard navigation shortcuts and display theme.').classes('text-xs text-slate-600')

                    def _open_shortcuts():
                        dlg.close()
                        ui.run_javascript('window.LibreAccessibility && window.LibreAccessibility.showHelp()')

                    with ui.row().classes(
                        'w-full items-center justify-between gap-3 p-3 rounded-xl bg-white border border-slate-200 '
                        'hover:border-indigo-300 cursor-pointer transition-colors min-h-[48px]'
                    ).props('role="button" tabindex="0" data-testid="a11y-dialog-shortcuts-btn"').on(
                        'click', _open_shortcuts
                    ):
                        with ui.row().classes('items-center gap-2.5 min-w-0'):
                            ui.icon('keyboard', size='20px').classes('text-indigo-600 shrink-0')
                            with ui.column().classes('gap-0 min-w-0'):
                                ui.label('Keyboard Shortcuts').classes('text-xs font-bold text-slate-900 leading-tight')
                                ui.label('View navigation, search & reader hotkeys').classes('text-xs text-slate-600 leading-tight')
                        ui.label('?').classes(
                            'text-xs font-mono font-bold text-slate-600 bg-slate-100 border border-slate-200 '
                            'px-2 py-0.5 rounded shrink-0'
                        )

                    theme_label_ref = {'el': None, 'icon': None}

                    def _toggle_theme_here():
                        new_mode = toggle_theme_mode()
                        if theme_label_ref['el']:
                            theme_label_ref['el'].set_text(
                                'Dark Mode (Active)' if new_mode == 'dark' else 'Light Mode (Active)'
                            )
                        if theme_label_ref['icon']:
                            theme_label_ref['icon'].props(
                                f'name={"light_mode" if new_mode == "dark" else "dark_mode"}'
                            )
                        ui.notify(f'Switched to {new_mode} theme', type='info', position='bottom-right', timeout=1500)

                    is_dark = get_theme_mode() == 'dark'
                    with ui.row().classes(
                        'w-full items-center justify-between gap-3 p-3 rounded-xl bg-white border border-slate-200 '
                        'hover:border-indigo-300 cursor-pointer transition-colors min-h-[48px]'
                    ).props('role="button" tabindex="0" data-testid="a11y-dialog-theme-btn"').on(
                        'click', _toggle_theme_here
                    ):
                        with ui.row().classes('items-center gap-2.5 min-w-0'):
                            theme_label_ref['icon'] = ui.icon(
                                'light_mode' if is_dark else 'dark_mode', size='20px'
                            ).classes('text-indigo-600 shrink-0')
                            with ui.column().classes('gap-0 min-w-0'):
                                ui.label('Appearance Theme').classes('text-xs font-bold text-slate-900 leading-tight')
                                theme_label_ref['el'] = ui.label(
                                    'Dark Mode (Active)' if is_dark else 'Light Mode (Active)'
                                ).classes('text-xs text-slate-600 leading-tight')
                        ui.label('Switch').classes(
                            'text-xs font-bold text-indigo-600 bg-indigo-50 border border-indigo-200 '
                            'px-2.5 py-0.5 rounded-lg shrink-0'
                        )

                # 2. Account Security — Change Password
                with ui.column().classes(
                    'w-full gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center justify-between gap-2 w-full flex-wrap'):
                        with ui.row().classes('items-center gap-2'):
                            ui.icon('lock_reset', size='20px').classes('text-indigo-600')
                            with ui.column().classes('gap-0'):
                                ui.label('Change Password').classes('text-sm font-bold text-slate-900')
                                ui.label('Update your account password across Libre Library.').classes('text-xs text-slate-600')
                        with ui.row().classes('items-center gap-1.5'):
                            if avatar_url:
                                ui.image(avatar_url).classes('w-6 h-6 rounded-full object-cover border border-slate-200').props('no-spinner')
                            else:
                                ui.element('div').classes(
                                    'w-6 h-6 rounded-full bg-indigo-600 flex items-center justify-center text-white text-xs font-bold'
                                ).text = initials
                            ui.label(f'@{user_name}').classes('text-xs font-semibold text-slate-600')

                    cur_pwd = ui.input(
                        label='Current Password',
                        password=True,
                        password_toggle_button=True,
                    ).props(
                        'outlined dense stack-label rounded bg-color=white autocomplete="current-password"'
                    ).classes('w-full')
                    new_pwd = ui.input(
                        label='New Password (min 8 characters)',
                        password=True,
                        password_toggle_button=True,
                    ).props(
                        'outlined dense stack-label rounded bg-color=white autocomplete="new-password"'
                    ).classes('w-full')
                    cfm_pwd = ui.input(
                        label='Confirm New Password',
                        password=True,
                        password_toggle_button=True,
                    ).props(
                        'outlined dense stack-label rounded bg-color=white autocomplete="new-password"'
                    ).classes('w-full')

                    sec_err = ui.label('').classes('text-xs font-semibold text-red-600').props(
                        'role="alert" aria-live="polite"'
                    )
                    sec_err.set_visibility(False)

                    async def _submit_pwd_change():
                        sec_err.set_visibility(False)
                        if (new_pwd.value or '') != (cfm_pwd.value or ''):
                            sec_err.text = 'New passwords do not match.'
                            sec_err.set_visibility(True)
                            return
                        uid = app.storage.user.get('user_id')
                        if not uid:
                            sec_err.text = 'Session unavailable. Please sign in again.'
                            sec_err.set_visibility(True)
                            return
                        try:
                            await change_password(str(uid), cur_pwd.value or '', new_pwd.value or '')
                            cur_pwd.value = ''
                            new_pwd.value = ''
                            cfm_pwd.value = ''
                            dlg.close()
                            ui.notify('Password updated! Please sign in again with your new password.', type='positive')
                            await sign_out(everywhere=False)
                            ui.navigate.to('/login')
                        except AuthError as err:
                            sec_err.text = str(err)
                            sec_err.set_visibility(True)

                    ui.button('Update Password', icon='check', on_click=_submit_pwd_change).props(
                        'unelevated rounded-xl color=indigo no-caps data-testid="account-update-password-btn"'
                    ).classes('w-full sm:w-auto self-end min-h-[44px] font-bold px-5')

                # 3. Account Security & Sessions — Sign Out of All Devices
                with ui.column().classes(
                    'w-full gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center justify-between gap-2 w-full flex-wrap'):
                        with ui.row().classes('items-center gap-2'):
                            ui.icon('security', size='20px').classes('text-slate-700')
                            with ui.column().classes('gap-0'):
                                ui.label('Account Security & Sessions').classes('text-sm font-bold text-slate-900')
                                ui.label('Sign out of this browser or revoke all active sessions everywhere.').classes(
                                    'text-xs text-slate-600'
                                )
                        ui.label(user_role.upper()).classes(
                            'text-xs font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 '
                            'px-2 py-0.5 rounded-full tracking-wider'
                        )

                    async def _handle_sign_out_everywhere():
                        dlg.close()
                        await sign_out(everywhere=True)
                        ui.notify('Signed out of all devices.', type='info')
                        ui.navigate.to('/login')

                    def _handle_sign_out_this_device():
                        dlg.close()
                        clear_user_session()
                        ui.notify('Signed out successfully.', type='info')
                        ui.navigate.to('/login')

                    with ui.row().classes('w-full items-center justify-end gap-2 flex-wrap pt-1'):
                        ui.button('Sign out', icon='logout', on_click=_handle_sign_out_this_device).props(
                            'outline rounded-xl color=grey-7 no-caps'
                        ).classes('min-h-[44px] font-semibold px-4 text-xs')
                        ui.button(
                            'Sign out of all devices',
                            icon='devices',
                            on_click=_handle_sign_out_everywhere,
                        ).props(
                            'outline rounded-xl color=red-7 no-caps data-testid="account-signout-all-btn"'
                        ).classes('min-h-[44px] font-bold px-4 text-xs')

    dlg.open()
