"""Profile photo previews and owner-only photo actions."""

from nicegui import ui

from components.book_details.dialogs import open_cover_dialog


def render_profile_photo(kind, src, initials='', edit=None):
    is_cover = kind == 'cover'
    label = 'cover photo' if is_cover else 'profile photo'
    size = 'w-full h-32 sm:h-36' if is_cover else 'w-20 h-20 sm:w-24 sm:h-24 shrink-0'
    settings = None
    client = ui.context.client

    def preview():
        if settings:
            settings.set_visibility(False)
        if src:
            with client:
                open_cover_dialog(label.capitalize(), src, image_only=True)

    def open_editor(adjust):
        if settings:
            settings.set_visibility(False)
        with client:
            edit(adjust)

    with ui.element('div').classes(f'relative {size}').props(f'data-testid="profile-{kind}-frame"'):
        shape = 'rounded-full ring-4 ring-white shadow-md' if not is_cover else ''
        classes = f'w-full h-full flex items-center justify-center overflow-hidden select-none touch-manipulation {shape}'
        if src or edit:
            photo = ui.element('button').props(
                f'type=button aria-label="{"View" if src else "Manage"} {label}" data-testid="profile-{kind}-photo"'
            ).classes(classes)
        else:
            photo = ui.element('div').classes(classes)
        with photo:
            if src:
                ui.image(src).props('fit=cover no-spinner draggable=false alt=""').classes('w-full h-full pointer-events-none')
            else:
                ui.label(initials).classes('pointer-events-none')
                photo.classes('bg-indigo-600 text-white text-2xl font-black')
        if not edit:
            if src:
                photo.on('click', preview)
            return

        with ui.button(icon='settings').props(
            f'round unelevated dense aria-label="{label.capitalize()} settings" data-testid="profile-{kind}-settings"'
        ).classes('absolute right-2 bottom-2 z-10 libre-touch-target bg-slate-900 text-white') as settings:
            with ui.menu() as menu:
                ui.menu_item('Change photo', on_click=lambda: open_editor(False))
                if src:
                    ui.menu_item('Adjust photo', on_click=lambda: open_editor(True))
        settings.set_visibility(False)
        menu.on('hide', lambda: settings.set_visibility(False))

        def reveal_settings():
            settings.set_visibility(True)
            settings.run_method('focus')

        photo.props('aria-keyshortcuts="Shift+F10 ContextMenu"').style('-webkit-touch-callout: none')
        photo.on('pointerdown', reveal_settings, js_handler='''(event) => {
            if (event.button !== 0 || !event.isPrimary) return;
            const photo = event.currentTarget;
            clearTimeout(photo.pressTimer);
            clearTimeout(photo.heldResetTimer);
            photo.held = false;
            photo.moved = false;
            photo.pressPosition = [event.clientX, event.clientY];
            const cancelOnScroll = () => {
                photo.moved = true;
                clearTimeout(photo.pressTimer);
                window.removeEventListener('scroll', cancelOnScroll, true);
            };
            if (photo._cancelOnScroll) window.removeEventListener('scroll', photo._cancelOnScroll, true);
            photo._cancelOnScroll = cancelOnScroll;
            window.addEventListener('scroll', cancelOnScroll, true);
            photo.pressTimer = setTimeout(() => {
                window.removeEventListener('scroll', cancelOnScroll, true);
                if (!photo.isConnected) return;
                photo.held = true;
                emit();
            }, 500);
        }''')
        photo.on('pointermove', js_handler='''(event) => {
            const photo = event.currentTarget;
            const start = photo.pressPosition;
            if (start && Math.hypot(event.clientX - start[0], event.clientY - start[1]) > 10) {
                photo.moved = true;
                clearTimeout(photo.pressTimer);
                if (photo._cancelOnScroll) window.removeEventListener('scroll', photo._cancelOnScroll, true);
            }
        }''')
        for event in ('pointerup', 'pointerleave', 'pointercancel'):
            photo.on(event, js_handler='''(event) => {
                const photo = event.currentTarget;
                clearTimeout(photo.pressTimer);
                photo.pressPosition = null;
                if (photo._cancelOnScroll) window.removeEventListener('scroll', photo._cancelOnScroll, true);
                if (photo.held || photo.moved) {
                    clearTimeout(photo.heldResetTimer);
                    photo.heldResetTimer = setTimeout(() => {
                        photo.held = false;
                        photo.moved = false;
                    }, 450);
                }
            }''')
        photo.on('contextmenu.prevent', js_handler='event => event.preventDefault()')
        photo.on('keydown', reveal_settings, js_handler='''(event) => {
            if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
                event.preventDefault();
                emit();
            }
        }''')
        photo.on('click', preview if src else reveal_settings, js_handler='''(event) => {
            if ((!event.currentTarget.held && !event.currentTarget.moved) || event.detail === 0) emit();
            event.currentTarget.held = false;
            event.currentTarget.moved = false;
        }''' if src else 'event => { if (event.detail === 0) emit(); }')
