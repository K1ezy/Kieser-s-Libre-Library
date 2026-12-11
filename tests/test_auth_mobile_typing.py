"""Regression tests for handheld/mobile keyboard smoothness and zero-storm typing on /login and /signup."""

from inspect import getsource
from pathlib import Path
import unittest

from ui.pages.auth import (
    _auto_format_institutional_id,
    _build_institutional_id_guard_js,
    _build_lockout_countdown_js,
    _format_lockout_message,
    _password_strength,
    _set_field_error,
    login_page,
    signup_page,
)
from ui.pages.home import continue_reading_card

REPO_ROOT = Path(__file__).resolve().parent.parent


class _TrackingProps(dict):
    def __init__(self):
        super().__init__()
        self.calls = []

    def __call__(self, add=None, *, remove=None):
        self.calls.append((add, remove))


class _FakeField:
    def __init__(self):
        self._props = {}
        self.props = _TrackingProps()

    def sync_error_prop(self):
        self._props['error'] = self.props.get('error', False)


class _FakeErrorLabel:
    def __init__(self):
        self.text = ''
        self.visible = False
        self.visibility_calls = []

    def set_visibility(self, visible: bool):
        self.visible = bool(visible)
        self.visibility_calls.append(self.visible)


class TestAuthMobileTyping(unittest.TestCase):
    def test_set_field_error_is_strictly_idempotent(self):
        field = _FakeField()
        lbl = _FakeErrorLabel()

        # Clearing an already-clear field must produce ZERO DOM/WebSocket mutations
        _set_field_error(field, lbl, '')
        self.assertEqual(field.props.calls, [])
        self.assertEqual(lbl.visibility_calls, [])

        # Setting an error mutates once
        _set_field_error(field, lbl, 'Required')
        field.sync_error_prop()
        self.assertEqual(lbl.text, 'Required')
        self.assertTrue(lbl.visible)
        self.assertEqual(len(field.props.calls), 1)
        self.assertEqual(len(lbl.visibility_calls), 1)

        # Setting the exact same error again is a no-op
        _set_field_error(field, lbl, 'Required')
        self.assertEqual(len(field.props.calls), 1)
        self.assertEqual(len(lbl.visibility_calls), 1)

        # Clearing an active error mutates once
        _set_field_error(field, lbl, '')
        field.sync_error_prop()
        self.assertEqual(lbl.text, '')
        self.assertFalse(lbl.visible)
        self.assertEqual(len(field.props.calls), 2)
        self.assertEqual(len(lbl.visibility_calls), 2)

        # Clearing again is a no-op
        _set_field_error(field, lbl, '')
        self.assertEqual(len(field.props.calls), 2)
        self.assertEqual(len(lbl.visibility_calls), 2)

    def test_auto_format_institutional_id(self):
        self.assertEqual(_auto_format_institutional_id('2300125'), '23-00125')
        self.assertEqual(_auto_format_institutional_id('23-00125'), '23-00125')
        self.assertEqual(_auto_format_institutional_id('23'), '23')
        self.assertEqual(_auto_format_institutional_id('kieser'), 'kieser')

    def test_signup_id_guard_formats_native_input_and_binds_once(self):
        js = _build_institutional_id_guard_js(123)
        self.assertIn("getElementById('c123')", js)
        self.assertIn('if (!inp || inp.dataset.libreIdGuardBound) return', js)
        self.assertIn("inp.dataset.libreIdGuardBound = '1'", js)
        self.assertIn(r"raw.replace(/\D/g, '').slice(0, 7)", js)
        self.assertIn("digits.length > 2 ? digits.slice(0, 2) + '-' + digits.slice(2) : digits", js)
        self.assertIn('if (formatted === raw) return', js)
        self.assertIn('inp.setSelectionRange(caret, caret)', js)
        self.assertIn("inp.dispatchEvent(new Event('input', { bubbles: true }))", js)

    def test_id_length_limit_and_guard_are_signup_only(self):
        signup_src = getsource(signup_page)
        login_src = getsource(login_page)
        id_field = signup_src.split('institutional_id_input = ui.input(', 1)[1].split('.add_slot(', 1)[0]
        self.assertIn('maxlength="8"', id_field)
        self.assertIn('debounce="200"', id_field)
        self.assertIn('inputmode="numeric"', id_field)
        self.assertIn('_build_institutional_id_guard_js(institutional_id_input.id)), once=True)', signup_src)
        self.assertIn("institutional_id_input.on('blur', _on_signup_id_blur)", signup_src)
        self.assertNotIn('institutional_id_input.on_value_change', signup_src)
        self.assertNotIn('maxlength=', login_src)
        self.assertNotIn('_build_institutional_id_guard_js', login_src)

    def test_login_card_centers_and_scales_while_signup_keeps_mobile_alignment(self):
        login_src = getsource(login_page)
        signup_src = getsource(signup_page)
        for classes in ('items-center justify-center', 'libre-auth-page libre-auth-login', 'my-auto', 'min-h-[48px]'):
            self.assertIn(classes, login_src)
        for source in (login_src, signup_src):
            self.assertIn('max-w-[580px] lg:max-w-[620px]', source)
        self.assertIn('justify-start sm:justify-center', signup_src)

    def test_readers_show_pages_loading_copy(self):
        for viewer, old_label in (('epub', 'Loading book coordinates...'), ('pdf', 'Loading PDF coordinates...')):
            with self.subTest(viewer=viewer):
                html = (REPO_ROOT / 'static' / f'{viewer}-viewer' / 'index.html').read_text(encoding='utf-8')
                self.assertIn('<span id="page-info">Loading pages...</span>', html)
                self.assertNotIn(old_label, html)

    def test_continue_reading_card_uses_larger_mobile_cover_sizes(self):
        card_src = getsource(continue_reading_card)
        self.assertIn('w-20 min-[360px]:w-24 sm:w-28 md:w-32 lg:w-36 xl:w-40 aspect-[2/3]', card_src)
        self.assertNotIn('w-12 ', card_src)

    def test_password_strength_tiers(self):
        label_empty, _, prog_empty = _password_strength('')
        self.assertEqual(prog_empty, 0.0)
        self.assertIn('8', label_empty)

        label_short, _, _ = _password_strength('abc')
        self.assertIn('Too short', label_short)

        label_long, _, _ = _password_strength('a' * 80)
        self.assertIn('Too long', label_long)

        label_common, _, _ = _password_strength('password')
        self.assertIn('Too common', label_common)

        label_strong, _, prog_strong = _password_strength('Libre-Campus!2026')
        self.assertEqual(label_strong, 'Strong passphrase')
        self.assertEqual(prog_strong, 1.0)

    def test_auth_page_avoids_keystroke_storms_and_dvh_thrashing(self):
        auth_src = (REPO_ROOT / 'ui' / 'pages' / 'auth.py').read_text(encoding='utf-8')
        css_src = (REPO_ROOT / 'static' / 'css' / 'app.css').read_text(encoding='utf-8')

        # Debounce and 16px inner input font size prevent mobile zoom and keystroke WS storms
        self.assertIn('debounce="200"', auth_src)
        self.assertIn('input-class="text-base"', auth_src)

        # No server-side per-keystroke on_value_change callbacks fighting mobile IME/Gboard
        self.assertNotIn('institutional_id_input.on_value_change', auth_src)
        self.assertNotIn('pwd.on_value_change', auth_src)
        self.assertNotIn('identifier.on_value_change', auth_src)

        # Stable viewport height + top-aligned mobile flow prevent keyboard jump
        self.assertNotIn('min-h-[100dvh]', auth_src)
        self.assertIn('min-h-[100svh]', auth_src)
        self.assertIn('justify-start sm:justify-center', auth_src)

        # Explicit 16px native input lock in CSS
        self.assertIn('.libre-auth-page .q-field__native', css_src)
        self.assertIn('font-size: 16px;', css_src)

    def test_auth_header_shows_full_logo_on_all_viewports_with_dark_swap(self):
        auth_src = (REPO_ROOT / 'ui' / 'pages' / 'auth.py').read_text(encoding='utf-8')
        css_src = (REPO_ROOT / 'static' / 'css' / 'app.css').read_text(encoding='utf-8')

        self.assertIn('def _render_auth_header(', auth_src)
        self.assertIn('/static/Libre-Library_logo.svg', auth_src)
        self.assertIn('/static/Libre-Library_logo_white.svg', auth_src)
        self.assertNotIn('/static/Libre-Library_icon.svg', auth_src)
        self.assertNotIn('hidden sm:block', auth_src)

        self.assertIn('.libre-auth-logo-light', css_src)
        self.assertIn('.libre-auth-logo-dark', css_src)
        self.assertIn('.libre-auth-accent', css_src)

    def test_lockout_countdown_formatting_and_js_builder(self):
        self.assertEqual(_format_lockout_message(0), 'Cooldown finished. You can try signing in again.')
        self.assertEqual(
            _format_lockout_message(1),
            'Too many failed sign-in attempts. Please wait 1 second and try again.',
        )
        self.assertEqual(
            _format_lockout_message(29),
            'Too many failed sign-in attempts. Please wait 29 seconds and try again.',
        )
        self.assertEqual(
            _format_lockout_message(60),
            'Too many failed sign-in attempts. Please wait 1m and try again.',
        )
        self.assertEqual(
            _format_lockout_message(95),
            'Too many failed sign-in attempts. Please wait 1m 35s and try again.',
        )

        js = _build_lockout_countdown_js(30)
        self.assertIn('Date.now()', js)
        self.assertIn('login-form-error', js)
        self.assertIn('__libreStopLockout', js)
        self.assertIn('Cooldown finished. You can try signing in again.', js)


if __name__ == '__main__':
    unittest.main()
