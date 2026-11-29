"""House UI components for Libre-Library (FE2, AX1, AX3, AX6).

All new and updated screens should build on these seven primitives so
touch targets (>= 44x44px), semantic light/dark tokens, visible labels,
and ARIA attributes stay consistent across the app.
"""
from __future__ import annotations

import html as _html
from typing import Callable, Optional
from nicegui import ui


_BUTTON_VARIANTS = {
    "primary": (
        "bg-indigo-600 hover:bg-indigo-700 text-white font-semibold "
        "rounded-xl px-4 min-h-[44px] shadow-sm transition-colors cursor-pointer",
        "unelevated no-caps",
    ),
    "secondary": (
        "bg-slate-100 hover:bg-slate-200 text-slate-800 font-semibold "
        "rounded-xl px-4 min-h-[44px] border border-slate-200 transition-colors cursor-pointer",
        "flat no-caps",
    ),
    "ghost": (
        "text-slate-700 hover:bg-slate-100 font-medium "
        "rounded-xl px-3 min-h-[44px] transition-colors cursor-pointer",
        "flat no-caps",
    ),
    "danger": (
        "bg-red-600 hover:bg-red-700 text-white font-semibold "
        "rounded-xl px-4 min-h-[44px] shadow-sm transition-colors cursor-pointer",
        "unelevated no-caps",
    ),
}


def Button(
    text: str,
    *,
    on_click: Optional[Callable] = None,
    variant: str = "primary",
    icon: Optional[str] = None,
    classes: str = "",
    props: str = "",
    aria_label: Optional[str] = None,
) -> ui.button:
    """Standard house button (primary, secondary, ghost, danger) with >= 44px height."""
    if variant not in _BUTTON_VARIANTS:
        raise ValueError(f"Unsupported Button variant: {variant!r}")
    base_classes, base_props = _BUTTON_VARIANTS[variant]
    btn = ui.button(text, icon=icon, on_click=on_click)
    btn.props(f"{base_props} {props}".strip())
    btn.classes(f"{base_classes} {classes}".strip())
    if aria_label:
        escaped_aria = aria_label.replace('"', "&quot;")
        btn.props(f'aria-label="{escaped_aria}"')
    return btn


def IconButton(
    icon: str,
    *,
    label: str,
    on_click: Optional[Callable] = None,
    variant: str = "ghost",
    classes: str = "",
    props: str = "",
    tooltip: bool = True,
) -> ui.button:
    """Icon-only button that REQUIRES an accessible `label` (AX1) and >= 44x44px hit area (AX6)."""
    clean_label = (label or "").strip()
    if not clean_label:
        raise ValueError("IconButton requires a non-empty accessible `label` (AX1).")

    variant_styles = {
        "ghost": ("text-slate-700 hover:bg-slate-100", "flat round"),
        "primary": ("bg-indigo-600 hover:bg-indigo-700 text-white", "unelevated round"),
        "secondary": ("bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-200", "flat round"),
        "danger": ("text-red-600 hover:bg-red-50", "flat round"),
    }
    base_classes, base_props = variant_styles.get(variant, variant_styles["ghost"])
    escaped = clean_label.replace('"', "&quot;")
    btn = ui.button(icon=icon, on_click=on_click)
    btn.props(f'{base_props} aria-label="{escaped}" {props}'.strip())
    btn.classes(
        f"libre-touch-target min-w-[44px] min-h-[44px] cursor-pointer transition-colors {base_classes} {classes}".strip()
    )
    if tooltip:
        with btn:
            ui.tooltip(clean_label)
    return btn


def Card(
    *,
    classes: str = "",
    padding: str = "p-5",
) -> ui.card:
    """Semantic surface card supporting light and dark themes (FE1)."""
    return ui.card().classes(
        f"surface-card rounded-2xl shadow-sm {padding} {classes}".strip()
    ).props("flat")


def PageHeader(
    title: str,
    *,
    subtitle: str = "",
    eyebrow: str = "",
    icon: Optional[str] = None,
    classes: str = "",
) -> ui.row:
    """Fluid page header row (RW4). Use as a context manager to add right-aligned actions."""
    row = ui.row().classes(
        f"w-full items-center justify-between gap-4 flex-wrap mb-5 {classes}".strip()
    )
    with row:
        with ui.column().classes("gap-1 min-w-0"):
            if eyebrow:
                ui.label(eyebrow).classes(
                    "text-xs font-bold uppercase tracking-wider text-indigo-600"
                )
            with ui.row().classes("items-center gap-2.5"):
                if icon:
                    ui.icon(icon, size="28px").classes("text-indigo-600 shrink-0")
                ui.label(title).classes("libre-page-title")
            if subtitle:
                ui.label(subtitle).classes("text-sm text-muted-ink")
    return row


def EmptyState(
    title: str,
    description: str,
    *,
    icon: str = "inbox",
    action_label: Optional[str] = None,
    on_action: Optional[Callable] = None,
    action_href: Optional[str] = None,
    classes: str = "",
) -> ui.column:
    """Actionable empty state explaining what to do next (FE2, Phase 10)."""
    box = ui.column().classes(
        f"w-full items-center justify-center text-center py-12 px-6 rounded-2xl "
        f"border border-dashed border-slate-300 surface-card gap-3 {classes}".strip()
    )
    with box:
        ui.icon(icon, size="40px").classes("text-indigo-500")
        ui.label(title).classes("text-base font-bold text-primary-ink")
        ui.label(description).classes("text-sm text-muted-ink max-w-md")
        if action_label:
            if on_action is not None:
                Button(action_label, on_click=on_action, variant="primary", classes="mt-2")
            elif action_href:
                Button(
                    action_label,
                    on_click=lambda: ui.navigate.to(action_href),
                    variant="primary",
                    classes="mt-2",
                )
    return box


def StatTile(
    label: str,
    value: str | int,
    *,
    icon: Optional[str] = None,
    helper: str = "",
    accent_class: str = "text-indigo-600",
    classes: str = "",
) -> ui.card:
    """Compact metric card with accessible contrast and optional helper line."""
    card = Card(padding="p-4", classes=f"flex-1 min-w-[140px] {classes}".strip())
    with card:
        with ui.row().classes("w-full items-center justify-between gap-2"):
            ui.label(label).classes("text-xs font-semibold uppercase tracking-wide text-muted-ink")
            if icon:
                ui.icon(icon, size="20px").classes(accent_class)
        ui.label(str(value)).classes("text-2xl font-extrabold text-primary-ink mt-1 leading-tight")
        if helper:
            ui.label(helper).classes("text-xs text-muted-ink mt-1")
    return card


class FormField:
    """Accessible form field wrapper with visible label, helper text, and inline error (AX3)."""

    def __init__(
        self,
        label: str,
        *,
        field_id: str,
        helper_text: str = "",
        required: bool = False,
        classes: str = "",
    ) -> None:
        self.field_id = field_id
        self.error_id = f"{field_id}-error"
        self.helper_id = f"{field_id}-helper"
        self.container = ui.column().classes(f"w-full gap-1.5 {classes}".strip())
        with self.container:
            req_mark = ' <span class="text-red-600" aria-hidden="true">*</span>' if required else ""
            safe_id = _html.escape(field_id, quote=True)
            safe_label = _html.escape(label, quote=False)
            ui.html(
                f'<label for="{safe_id}" class="text-sm font-semibold text-primary-ink">'
                f"{safe_label}{req_mark}</label>",
                sanitize=False,
            )
            self.slot = ui.column().classes("w-full gap-0")
            self.helper_label = (
                ui.label(helper_text)
                .classes("text-xs text-muted-ink")
                .props(f'id="{self.helper_id}"')
            )
            if not helper_text:
                self.helper_label.set_visibility(False)
            self.error_label = (
                ui.label("")
                .classes("text-xs font-medium text-red-600")
                .props(f'id="{self.error_id}" role="alert" aria-live="polite"')
            )
            self.error_label.set_visibility(False)

    def __enter__(self) -> ui.column:
        return self.slot.__enter__()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.slot.__exit__(exc_type, exc_val, exc_tb)

    def described_by(self) -> str:
        ids = [self.error_id]
        if self.helper_label.visible:
            ids.append(self.helper_id)
        return " ".join(ids)

    def set_error(self, message: str) -> None:
        msg = (message or "").strip()
        self.error_label.set_text(msg)
        self.error_label.set_visibility(bool(msg))

    def clear_error(self) -> None:
        self.set_error("")


__all__ = [
    "Button",
    "IconButton",
    "Card",
    "PageHeader",
    "EmptyState",
    "StatTile",
    "FormField",
]
