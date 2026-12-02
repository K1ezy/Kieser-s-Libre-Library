"""Accessible Account & Security Center modal (profile shortcuts, password update, session controls)."""

from nicegui import app, ui
from core.auth.jwt_handler import clear_user_session, get_current_user_role


def _get_initials(name_val: str, user_val: str) -> str:
    clean = (name_val or user_val or 'AD').strip()
    parts = clean.split()
    if len(parts) >= 2:
        return f'{parts[0][0]}{parts[1][0]}'.upper()
    return clean[:2].upper() if clean else 'AD'


def open_account_center_dialog() -> None:
    """Open the unified Account & Security modal accessible from any page."""
    from core.auth import AuthError, change_password, sign_out

    user_name = app.storage.user.get('username') or 'Account'
    full_name = app.storage.user.get('name') or user_name
    user_role = get_current_user_role()
    avatar_url = app.storage.user.get('avatar_url') or ''
    initials = _get_initials(full_name, user_name)

    with ui.dialog().props('aria-modal="true" aria-label="Account and Security"') as dlg:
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
                        ui.icon('manage_accounts', size='20px')
                    with ui.column().classes('gap-0 min-w-0'):
                        ui.label('Account & Security').classes('text-base font-black text-slate-900 leading-tight')
                        ui.label('Profile, password, and active sessions').classes('text-xs text-slate-600')

                ui.button(icon='close', on_click=dlg.close).props(
                    'flat round dense color=grey-7 aria-label="Close Account and Security dialog"'
                ).classes('min-w-[44px] min-h-[44px] shrink-0')

            # Scrollable body
            with ui.column().classes('w-full gap-4 p-5 overflow-y-auto flex-1'):
                # 1. Profile & Identity summary
                with ui.row().classes(
                    'w-full items-center justify-between gap-3 p-3.5 rounded-xl bg-slate-50 '
                    'border border-slate-200 flex-wrap'
                ):
                    with ui.row().classes('items-center gap-3 min-w-0 flex-1'):
                        with ui.element('div').classes(
                            'w-11 h-11 rounded-full overflow-hidden border border-slate-200 shrink-0 '
                            'flex items-center justify-center bg-slate-100'
                        ):
                            if avatar_url:
                                ui.image(avatar_url).classes('w-full h-full object-cover').props('no-spinner')
                            else:
                                ui.element('div').classes(
                                    'w-full h-full bg-indigo-600 flex items-center justify-center '
                                    'text-white text-sm font-bold select-none'
                                ).text = initials
                        with ui.column().classes('gap-0.5 min-w-0 flex-1'):
                            ui.label(full_name).classes('text-sm font-bold text-slate-900 truncate w-full')
                            with ui.row().classes('items-center gap-1.5 flex-wrap'):
                                ui.label(f'@{user_name}').classes('text-xs text-slate-600 truncate')
                                ui.label(user_role.upper()).classes(
                                    'text-xs font-bold text-indigo-700 bg-indigo-50 border border-indigo-200 '
                                    'px-2 py-0.5 rounded-full tracking-wider'
                                )

                    def _go_profile():
                        dlg.close()
                        ui.navigate.to('/profile')

                    ui.button('View Profile', icon='person', on_click=_go_profile).props(
                        'outline rounded-xl color=indigo no-caps data-libre-nav="/profile" data-testid="account-center-profile-btn"'
                    ).classes('min-h-[44px] font-bold px-3.5 text-xs shrink-0')

                # 2. Change Password
                with ui.column().classes(
                    'w-full gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center gap-2'):
                        ui.icon('lock_reset', size='20px').classes('text-indigo-600')
                        with ui.column().classes('gap-0'):
                            ui.label('Change Password').classes('text-sm font-bold text-slate-900')
                            ui.label('Update your account password across Libre Library.').classes('text-xs text-slate-600')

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

                # 3. Active Sessions & Sign Out
                with ui.column().classes(
                    'w-full gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center gap-2'):
                        ui.icon('security', size='20px').classes('text-slate-700')
                        with ui.column().classes('gap-0'):
                            ui.label('Sessions & Devices').classes('text-sm font-bold text-slate-900')
                            ui.label('Sign out of this browser or revoke all active sessions everywhere.').classes(
                                'text-xs text-slate-600'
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
