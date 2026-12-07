"""Unified Accessibility & Settings modal (text scale, motion, shortcuts, reader defaults & account security)."""

from __future__ import annotations

from nicegui import app, context, ui

from core.auth.jwt_handler import get_current_user_role
from core.database.mongo_manager import mongo_db
from ui.theme import (
    get_reduce_motion,
    get_text_scale,
    set_reduce_motion,
    set_text_scale,
)

READER_THEMES = {'light': 'Light', 'sepia': 'Sepia', 'dark': 'Dark', 'black': 'OLED Black'}
READER_FONTS = {'sans': 'Sans', 'serif': 'Serif', 'dyslexic': 'Dyslexic'}
READER_FONT_SIZES = {14: '14px', 16: '16px', 18: '18px', 20: '20px', 22: '22px'}
TEXT_SCALE_OPTIONS = {'100': '100% Default', '110': '110% Large', '120': '120% XL'}


def _get_initials(name_val: str, user_val: str) -> str:
    clean = (name_val or user_val or 'AD').strip()
    parts = clean.split()
    if len(parts) >= 2:
        return f'{parts[0][0]}{parts[1][0]}'.upper()
    return clean[:2].upper() if clean else 'AD'


def open_account_center_dialog() -> None:
    """Open the unified Accessibility, Default Reader Preferences & Account Security modal (zero duplicate controls)."""
    from core.auth import AuthError, change_password, sign_out

    uid = str(app.storage.user.get('user_id') or '')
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
                        ui.label('Text scale, motion comfort, reader defaults & security').classes('text-xs text-slate-600')

                ui.button(icon='close', on_click=dlg.close).props(
                    'flat round dense color=grey-7 aria-label="Close Accessibility dialog"'
                ).classes('min-w-[44px] min-h-[44px] shrink-0')

            # Scrollable body
            with ui.column().classes('w-full gap-4 p-5 overflow-y-auto flex-1'):
                # 1. Accessibility & Comfort (unique controls; Light/Dark toggle lives in header/Account Menu)
                with ui.column().classes(
                    'w-full gap-2.5 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center gap-2'):
                        ui.icon('tune', size='20px').classes('text-indigo-600')
                        with ui.column().classes('gap-0'):
                            ui.label('Accessibility & Comfort').classes('text-sm font-bold text-slate-900')
                            ui.label('Interface text size, reduced motion & keyboard shortcuts.').classes('text-xs text-slate-600')

                    with ui.row().classes(
                        'w-full items-center justify-between gap-3 p-3 rounded-xl bg-white border border-slate-200 flex-wrap'
                    ):
                        with ui.row().classes('items-center gap-2.5 min-w-0'):
                            ui.icon('format_size', size='20px').classes('text-indigo-600 shrink-0')
                            with ui.column().classes('gap-0 min-w-0'):
                                ui.label('App Text Scale').classes('text-xs font-bold text-slate-900 leading-tight')
                                ui.label('Resize interface text across pages').classes('text-xs text-slate-600 leading-tight')

                        ui.toggle(
                            TEXT_SCALE_OPTIONS,
                            value=get_text_scale(),
                            on_change=lambda e: set_text_scale(str(e.value)),
                        ).props(
                            'no-caps unelevated dense toggle-color=indigo color=slate-1 text-color=slate-8 data-testid="a11y-text-scale-toggle"'
                        ).classes('rounded-xl border border-slate-200 text-xs font-bold')

                    with ui.row().classes(
                        'w-full items-center justify-between gap-3 p-3 rounded-xl bg-white border border-slate-200 min-h-[48px]'
                    ):
                        with ui.row().classes('items-center gap-2.5 min-w-0'):
                            ui.icon('motion_photos_off', size='20px').classes('text-indigo-600 shrink-0')
                            with ui.column().classes('gap-0 min-w-0'):
                                ui.label('Reduce Motion').classes('text-xs font-bold text-slate-900 leading-tight')
                                ui.label('Minimize page transitions and 3D card flips').classes('text-xs text-slate-600 leading-tight')
                        ui.switch(
                            value=get_reduce_motion(),
                            on_change=lambda e: set_reduce_motion(bool(e.value)),
                        ).props('color=indigo aria-label="Reduce Motion" data-testid="a11y-reduce-motion-switch"')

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

                # 2. Default Reading Preferences (wired to mongo_db reader preferences)
                with ui.column().classes(
                    'w-full gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('w-full items-center justify-between gap-2'):
                        with ui.row().classes('items-center gap-2'):
                            ui.icon('auto_stories', size='20px').classes('text-indigo-600')
                            with ui.column().classes('gap-0'):
                                ui.label('Default Reader Preferences').classes('text-sm font-bold text-slate-900')
                                ui.label('Applied automatically when opening books in the reader.').classes('text-xs text-slate-600')
                        pref_status = ui.label('').classes('text-xs font-bold text-emerald-600')

                    prefs_loading = {'active': True}

                    async def _save_reader_pref(**updates):
                        if prefs_loading['active'] or not uid:
                            return
                        try:
                            await mongo_db.save_reader_preferences(uid, updates)
                            pref_status.set_text('Saved')
                        except Exception:
                            ui.notify('Could not save reader preference.', type='warning')

                    with ui.grid().classes('w-full grid-cols-1 sm:grid-cols-3 gap-2.5'):
                        reader_theme_sel = ui.select(
                            READER_THEMES,
                            value='light',
                            label='Reader Theme',
                            on_change=lambda e: _save_reader_pref(theme=e.value),
                        ).props('outlined dense stack-label bg-color=white data-testid="a11y-reader-theme-select"').classes('w-full text-xs')

                        reader_font_sel = ui.select(
                            READER_FONTS,
                            value='sans',
                            label='Reading Font',
                            on_change=lambda e: _save_reader_pref(font_family=e.value),
                        ).props('outlined dense stack-label bg-color=white data-testid="a11y-reader-font-select"').classes('w-full text-xs')

                        reader_size_sel = ui.select(
                            READER_FONT_SIZES,
                            value=16,
                            label='Font Size',
                            on_change=lambda e: _save_reader_pref(font_size=int(e.value)),
                        ).props('outlined dense stack-label bg-color=white data-testid="a11y-reader-size-select"').classes('w-full text-xs')

                    async def _load_reader_prefs():
                        try:
                            if uid:
                                p = await mongo_db.get_reader_preferences(uid) or {}
                                if p.get('theme') in READER_THEMES:
                                    reader_theme_sel.value = p['theme']
                                if p.get('font_family') in READER_FONTS:
                                    reader_font_sel.value = p['font_family']
                                raw_sz = int(p.get('font_size') or 16)
                                nearest = min(READER_FONT_SIZES.keys(), key=lambda k: abs(k - raw_sz))
                                reader_size_sel.value = nearest
                        except Exception:
                            pass
                        finally:
                            prefs_loading['active'] = False

                    ui.timer(0.05, _load_reader_prefs, once=True)

                # 3. Account Security (Password + Sign Out of All Devices; single-device Sign Out lives in Account Menu)
                with ui.column().classes(
                    'w-full gap-3 p-4 rounded-xl border border-slate-200 bg-slate-50/70'
                ):
                    with ui.row().classes('items-center justify-between gap-2 w-full flex-wrap'):
                        with ui.row().classes('items-center gap-2'):
                            ui.icon('security', size='20px').classes('text-slate-700')
                            with ui.column().classes('gap-0'):
                                ui.label('Account Security').classes('text-sm font-bold text-slate-900')
                                ui.label('Update password or revoke sessions on every device.').classes('text-xs text-slate-600')
                        with ui.row().classes('items-center gap-1.5'):
                            if avatar_url:
                                ui.image(avatar_url).classes('w-6 h-6 rounded-full object-cover border border-slate-200').props('no-spinner')
                            else:
                                ui.element('div').classes(
                                    'w-6 h-6 rounded-full bg-indigo-600 flex items-center justify-center text-white text-xs font-bold'
                                ).text = initials
                            ui.label(f'@{user_name} · {user_role.upper()}').classes('text-xs font-bold text-indigo-700')

                    with ui.expansion('Change Password', icon='lock_reset').props(
                        'dense header-class="text-xs font-bold text-slate-900 rounded-xl" data-testid="account-change-pwd-expansion"'
                    ).classes('w-full bg-white rounded-xl border border-slate-200'):
                        with ui.column().classes('w-full gap-2.5 p-3 pt-1'):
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
                                if not uid:
                                    sec_err.text = 'Session unavailable. Please sign in again.'
                                    sec_err.set_visibility(True)
                                    return
                                try:
                                    await change_password(uid, cur_pwd.value or '', new_pwd.value or '')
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
                            ).classes('w-full sm:w-auto self-end min-h-[44px] font-bold px-5 text-xs')

                    async def _handle_sign_out_everywhere():
                        dlg.close()
                        await sign_out(everywhere=True)
                        ui.notify('Signed out of all devices.', type='info')
                        ui.navigate.to('/login')

                    with ui.row().classes('w-full items-center justify-end pt-1'):
                        ui.button(
                            'Sign out of all devices',
                            icon='devices',
                            on_click=_handle_sign_out_everywhere,
                        ).props(
                            'outline rounded-xl color=red-7 no-caps data-testid="account-signout-all-btn"'
                        ).classes('min-h-[44px] font-bold px-4 text-xs')

    dlg.open()
