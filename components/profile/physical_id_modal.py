"""High-definition Front & Back Physical ID 3D Solid-Drawing Inspector with anti-extraction protection.

Visual & motion polish (Solid Drawing in 3D):
- True laminated PVC card volume (`8px` extruded thickness with left/right/top/bottom specular edge walls).
- Dynamic glossy lamination glare + subtle pointer-driven 3D parallax tilt (`±9deg`) + grounded cast shadow.
- Smooth GPU-accelerated flip animation with subtle lift & settle (`680ms cubic-bezier(0.22, 1, 0.36, 1)`).

Security layers:
1. Short-lived HMAC-signed URLs bound to (viewer_id, target_user_id, side) with 90s TTL.
2. Same-origin `no-store` fetch drawn onto HTML5 <canvas> (no direct <img src> in DOM) + immediate blob revocation.
3. Dynamic subtle forensic watermark painted into the canvas pixels (viewer username + timestamp).
4. Transparent interaction shield blocking right-click save, mobile long-press save, drag-out, and print-to-PDF.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Callable, Optional
from nicegui import app, context, ui

from core.auth.jwt_handler import get_current_user_role
from core.database.mongo_manager import mongo_db
from core.utils.media_handler import (
    async_save_user_physical_id,
    extract_upload_file,
    sign_physical_id_view_url,
)
from core.utils.security_utils import safe_js_string

PHYSICAL_ID_FLIP_CSS = """
.libre-id-scene {
    --id-depth: 8px;
    --id-half: 4px;
    --flip-y: 0deg;
    --glare-x: 35%;
    --glare-y: 25%;
    --glare-op: 0;
    perspective: 1200px;
    -webkit-perspective: 1200px;
    width: min(88vw, 480px);
    aspect-ratio: 1.586 / 1;
    max-height: 62dvh;
    margin: 6px auto 14px auto;
    position: relative;
    contain: layout style;
    touch-action: manipulation;
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
    -webkit-tap-highlight-color: transparent;
}
.libre-id-shadow {
    position: absolute;
    left: 4%;
    right: 4%;
    bottom: -16px;
    height: 26px;
    border-radius: 50%;
    background: radial-gradient(ellipse at center, rgba(2, 6, 23, 0.52) 0%, rgba(2, 6, 23, 0.18) 42%, rgba(2, 6, 23, 0.0) 74%);
    pointer-events: none;
}
.libre-id-card {
    position: relative;
    width: 100%;
    height: 100%;
    transform-style: preserve-3d;
    -webkit-transform-style: preserve-3d;
    transform: translateZ(-4px) rotateX(0deg) rotateY(0deg);
    -webkit-transform: translateZ(-4px) rotateX(0deg) rotateY(0deg);
    will-change: transform;
    touch-action: manipulation;
    cursor: pointer;
    outline: none;
}
.libre-id-card.is-tilting {
    transition: transform 90ms linear;
}
.libre-id-card.is-tilt-reset {
    transition: transform 280ms cubic-bezier(0.22, 1, 0.36, 1);
}
.libre-id-card:focus-visible {
    outline: 3px solid #818cf8;
    outline-offset: 6px;
    border-radius: 1rem;
}
/* Solid 3D PVC Front & Back Faces separated by 8px */
.libre-id-face {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    backface-visibility: hidden;
    -webkit-backface-visibility: hidden;
    border-radius: 0.9rem;
    overflow: hidden;
    background: #0f172a;
    border: 1.5px solid rgba(226, 232, 240, 0.7);
    box-shadow: 0 12px 24px -10px rgba(2, 6, 23, 0.45);
    display: flex;
    align-items: center;
    justify-content: center;
}
.libre-id-face--front {
    transform: rotateY(0deg) translateZ(4px);
    -webkit-transform: rotateY(0deg) translateZ(4px);
}
.libre-id-face--back {
    transform: rotateY(180deg) translateZ(4px);
    -webkit-transform: rotateY(180deg) translateZ(4px);
}
/* Solid 3D Extruded PVC Card Edges (visible thickness during rotation & tilt) */
.libre-id-edge {
    position: absolute;
    pointer-events: none;
    backface-visibility: visible;
    -webkit-backface-visibility: visible;
    background: linear-gradient(180deg, #f8fafc 0%, #cbd5e1 45%, #94a3b8 100%);
}
.libre-id-edge--right {
    top: 10px;
    bottom: 10px;
    right: -4px;
    width: 8px;
    transform: rotateY(90deg);
    -webkit-transform: rotateY(90deg);
}
.libre-id-edge--left {
    top: 10px;
    bottom: 10px;
    left: -4px;
    width: 8px;
    transform: rotateY(-90deg);
    -webkit-transform: rotateY(-90deg);
}
.libre-id-edge--top {
    left: 10px;
    right: 10px;
    top: -4px;
    height: 8px;
    transform: rotateX(90deg);
    -webkit-transform: rotateX(90deg);
}
.libre-id-edge--bottom {
    left: 10px;
    right: 10px;
    bottom: -4px;
    height: 8px;
    transform: rotateX(-90deg);
    -webkit-transform: rotateX(-90deg);
    background: linear-gradient(180deg, #cbd5e1 0%, #64748b 100%);
}
/* Laminated Glossy Specular Sheen (desktop fine-pointer hover only; zero blend-mode stall) */
.libre-id-glare {
    position: absolute;
    inset: 0;
    z-index: 3;
    pointer-events: none;
    background: radial-gradient(
        circle at var(--glare-x) var(--glare-y),
        rgba(255, 255, 255, 0.36) 0%,
        rgba(255, 255, 255, 0.12) 28%,
        rgba(255, 255, 255, 0) 62%
    );
    opacity: var(--glare-op);
    transition: opacity 220ms ease;
}
@media (hover: none), (pointer: coarse), (max-width: 640px) {
    .libre-id-face {
        box-shadow: none;
    }
    .libre-id-glare {
        display: none !important;
    }
}
@media (hover: hover) and (pointer: fine) {
    .libre-id-shadow {
        transition: transform 420ms cubic-bezier(0.22, 1, 0.36, 1), opacity 420ms ease;
    }
    .libre-id-scene:hover .libre-id-shadow {
        transform: scaleX(1.04) translateY(3px);
        opacity: 0.88;
    }
}
.libre-id-canvas {
    width: 100%;
    height: 100%;
    display: block;
    background: #ffffff;
    image-rendering: -webkit-optimize-contrast;
    pointer-events: none;
    user-select: none;
    -webkit-touch-callout: none;
}
.libre-id-shield {
    position: absolute;
    inset: 0;
    z-index: 4;
    background: transparent;
    touch-action: manipulation;
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
}
@media print {
    .libre-id-scene,
    [data-testid="physical-id-modal"] {
        display: none !important;
        visibility: hidden !important;
    }
}
html[data-reduce-motion="true"] .libre-id-card {
    transition: none !important;
    transform: none !important;
}
html[data-reduce-motion="true"] .libre-id-edge,
html[data-reduce-motion="true"] .libre-id-glare {
    display: none !important;
}
html[data-reduce-motion="true"] .libre-id-card .libre-id-face--back {
    transform: none !important;
    opacity: 0;
    pointer-events: none;
    transition: opacity 180ms ease;
}
html[data-reduce-motion="true"] .libre-id-card.is-flipped .libre-id-face--front {
    opacity: 0;
    pointer-events: none;
}
html[data-reduce-motion="true"] .libre-id-card.is-flipped .libre-id-face--back {
    opacity: 1;
    pointer-events: auto;
}
@media (prefers-reduced-motion: reduce) {
    .libre-id-card {
        transition: none !important;
        transform: none !important;
    }
    .libre-id-edge,
    .libre-id-glare {
        display: none !important;
    }
    .libre-id-card .libre-id-face--back {
        transform: none !important;
        opacity: 0;
        pointer-events: none;
        transition: opacity 180ms ease;
    }
    .libre-id-card.is-flipped .libre-id-face--front {
        opacity: 0;
        pointer-events: none;
    }
    .libre-id-card.is-flipped .libre-id-face--back {
        opacity: 1;
        pointer-events: auto;
    }
}
"""


def _placeholder_face_html(side_label: str) -> str:
    return (
        '<div style="width:100%;height:100%;display:flex;flex-direction:column;align-items:center;'
        'justify-content:center;gap:8px;padding:20px;text-align:center;'
        'background:linear-gradient(135deg,#1e293b 0%,#0f172a 100%);color:#e2e8f0;">'
        '<span class="material-icons" style="font-size:40px;color:#818cf8;opacity:0.9;">badge</span>'
        f'<div style="font-size:14px;font-weight:800;letter-spacing:0.02em;">No {side_label} ID Photo Uploaded</div>'
        f'<div style="font-size:12px;color:#cbd5e1;max-width:280px;">Use <b>Upload / Update ID</b> below to add a clear photo of the {side_label.lower()} side.</div>'
        '</div>'
    )


def _canvas_paint_js(canvas_id: str, signed_url: str, watermark_text: str) -> str:
    """Fetches signed protected image with no-store, paints crisp HiDPI canvas + subtle watermark, revokes blob."""
    return f"""
    (async () => {{
        const canvas = document.getElementById({safe_js_string(canvas_id)});
        if (!canvas) return;
        try {{
            const resp = await fetch({safe_js_string(signed_url)}, {{
                credentials: 'same-origin',
                cache: 'no-store',
                headers: {{ 'X-Libre-ID-View': '1' }},
            }});
            if (!resp.ok) return;
            const blob = await resp.blob();
            const objUrl = URL.createObjectURL(blob);
            const img = new Image();
            img.decoding = 'async';
            img.onload = () => {{
                try {{
                    const isHandheld = window.innerWidth <= 640 || (window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
                    const dpr = Math.min(window.devicePixelRatio || 1, 3);
                    const rect = canvas.getBoundingClientRect();
                    const w = isHandheld
                        ? Math.min(1440, Math.max(960, Math.round((rect.width || 360) * Math.max(dpr, 2))))
                        : Math.min(2400, Math.max(img.naturalWidth || 1600, Math.round(640 * Math.max(dpr, 2))));
                    const h = Math.round(w / 1.586);
                    canvas.width = w;
                    canvas.height = h;
                    const ctx = canvas.getContext('2d');
                    if (!ctx) return;
                    ctx.imageSmoothingEnabled = true;
                    ctx.imageSmoothingQuality = 'high';
                    ctx.fillStyle = '#ffffff';
                    ctx.fillRect(0, 0, w, h);
                    const scale = Math.min(w / img.naturalWidth, h / img.naturalHeight);
                    const dw = img.naturalWidth * scale;
                    const dh = img.naturalHeight * scale;
                    ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh);

                    ctx.save();
                    ctx.translate(w / 2, h / 2);
                    ctx.rotate(-0.32);
                    ctx.font = `700 ${{Math.max(18, Math.round(w * 0.022))}}px system-ui, sans-serif`;
                    ctx.fillStyle = 'rgba(15, 23, 42, 0.085)';
                    ctx.textAlign = 'center';
                    const wm = {safe_js_string(watermark_text)};
                    for (let y = -h; y <= h; y += Math.round(h * 0.36)) {{
                        ctx.fillText(wm, 0, y);
                    }}
                    ctx.restore();
                }} finally {{
                    URL.revokeObjectURL(objUrl);
                }}
            }};
            img.onerror = () => URL.revokeObjectURL(objUrl);
            img.src = objUrl;
        }} catch (_err) {{}}
    }})();
    """


def _bind_solid_3d_tilt_js(scene_id: str, card_id: str) -> str:
    """Binds lightweight GPU pointer tilt & specular glare on desktop fine-pointer devices only."""
    return f"""
    (() => {{
        if (!window.matchMedia) return;
        if (document.documentElement.getAttribute('data-reduce-motion') === 'true') return;
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
        if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;
        const scene = document.getElementById({safe_js_string(scene_id)});
        const card = document.getElementById({safe_js_string(card_id)});
        if (!scene || !card || scene.dataset.tiltBound) return;
        scene.dataset.tiltBound = '1';
        scene.addEventListener('pointermove', (e) => {{
            if (card.classList.contains('is-flipping') || e.pointerType !== 'mouse') return;
            const r = scene.getBoundingClientRect();
            const nx = Math.max(-1, Math.min(1, ((e.clientX - r.left) / r.width) * 2 - 1));
            const ny = Math.max(-1, Math.min(1, ((e.clientY - r.top) / r.height) * 2 - 1));
            const baseDeg = (parseInt(card.dataset.flipTurns || '0', 10) || 0) * 180;
            const ty = (nx * 9).toFixed(2);
            const tx = (-ny * 7).toFixed(2);
            card.classList.remove('is-tilt-reset');
            card.classList.add('is-tilting');
            card.style.transform = `translateZ(-4px) rotateX(${{tx}}deg) rotateY(${{(baseDeg + Number(ty)).toFixed(2)}}deg)`;
            scene.style.setProperty('--glare-x', `${{(((e.clientX - r.left) / r.width) * 100).toFixed(1)}}%`);
            scene.style.setProperty('--glare-y', `${{(((e.clientY - r.top) / r.height) * 100).toFixed(1)}}%`);
            scene.style.setProperty('--glare-op', '0.26');
        }});
        scene.addEventListener('pointerleave', () => {{
            if (card.classList.contains('is-flipping')) return;
            const baseDeg = (parseInt(card.dataset.flipTurns || '0', 10) || 0) * 180;
            card.classList.remove('is-tilting');
            card.classList.add('is-tilt-reset');
            card.style.transform = `translateZ(-4px) rotateX(0deg) rotateY(${{baseDeg}}deg)`;
            scene.style.setProperty('--glare-op', '0');
        }});
    }})();
    """


def _clockwise_flip_js(scene_id: str, card_id: str, pill_id: str, force_back: bool = False) -> str:
    """Compositor-thread WAAPI monotonic clockwise +180deg flip (0 -> 180 -> 360 -> 540...) for 60/120fps mobile & desktop."""
    guard = "if((cur%2)===1)return;" if force_back else ""
    return (
        f"(function(){{"
        f"const s=document.getElementById('{scene_id}');"
        f"const c=document.getElementById('{card_id}');"
        f"const p=document.getElementById('{pill_id}');"
        f"if(!s||!c)return;"
        f"if(c.classList.contains('is-flipping'))return;"
        f"const cur=parseInt(c.dataset.flipTurns||'0',10)||0;"
        f"{guard}"
        f"const next=cur+1;"
        f"const fromDeg=cur*180;"
        f"const startT=c.style.transform||('translateZ(-4px) rotateX(0deg) rotateY('+fromDeg+'deg)');"
        f"const midDeg=fromDeg+90;"
        f"const toDeg=next*180;"
        f"c.dataset.flipTurns=String(next);"
        f"s.style.setProperty('--flip-y',toDeg+'deg');"
        f"s.style.setProperty('--glare-op','0');"
        f"const isBack=(next%2)===1;"
        f"c.classList.toggle('is-flipped',isBack);"
        f"if(p)p.textContent=isBack?'BACK · Tap to flip':'FRONT · Tap to flip';"
        f"if(document.documentElement.getAttribute('data-reduce-motion')==='true'||(window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches))return;"
        f"c.classList.remove('is-tilting','is-tilt-reset');"
        f"c.classList.add('is-flipping');"
        f"if(c._libreAnim){{try{{c._libreAnim.cancel();}}catch(_e){{}}}}"
        f"const endT='translateZ(-4px) rotateX(0deg) rotateY('+toDeg+'deg)';"
        f"if(typeof c.animate==='function'){{"
        f"const anim=c.animate(["
        f"{{transform:startT,offset:0}},"
        f"{{transform:'translateZ(10px) rotateX(0deg) rotateY('+midDeg+'deg)',offset:0.5}},"
        f"{{transform:endT,offset:1}}"
        f"],{{duration:620,easing:'cubic-bezier(0.22, 1, 0.36, 1)',fill:'forwards'}});"
        f"c._libreAnim=anim;"
        f"anim.onfinish=function(){{"
        f"c.style.transform=endT;"
        f"if(c._libreAnim===anim){{c._libreAnim=null;c.classList.remove('is-flipping');}}"
        f"try{{anim.cancel();}}catch(_e){{}}"
        f"}};"
        f"}}else{{"
        f"c.style.transform=endT;"
        f"c.classList.remove('is-flipping');"
        f"}}"
        f"}})()"
    )


async def open_physical_id_modal(
    *,
    target_user_id: str,
    owner_name: str = "Library Member",
    inst_id: str = "",
    id_front_url: Optional[str] = None,
    id_back_url: Optional[str] = None,
    on_updated: Optional[Callable[[], Any]] = None,
) -> None:
    """
    Opens the compact, protected Solid-3D Physical ID Inspector modal.
    Clicking/tapping the solid PVC card smoothly flips it in 3D between Front and Back.
    """
    if id_front_url is None and id_back_url is None and target_user_id:
        profile = await mongo_db.get_user_profile(target_user_id) or {}
        id_front_url = profile.get("id_front_url") or ""
        id_back_url = profile.get("id_back_url") or ""
        if not owner_name or owner_name == "Library Member":
            owner_name = profile.get("name") or profile.get("username") or "Library Member"
        if not inst_id:
            inst_id = profile.get("institutional_id") or profile.get("student_id") or ""

    state = {
        "has_front": bool(id_front_url),
        "has_back": bool(id_back_url),
        "show_upload": False,
    }
    token = uuid.uuid4().hex[:8]
    scene_dom_id = f"libre-id-scene-{token}"
    card_dom_id = f"libre-id-card-{token}"
    pill_dom_id = f"libre-id-pill-{token}"
    front_canvas_id = f"libre-id-front-{token}"
    back_canvas_id = f"libre-id-back-{token}"

    current_uid = str(app.storage.user.get("user_id") or "")
    viewer_name = str(app.storage.user.get("username") or "VERIFIED USER").upper()
    current_role = get_current_user_role()
    can_upload = (current_uid == str(target_user_id)) or (current_role in ("admin", "librarian"))
    today_tag = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    watermark_text = f"NEMSU LIBRE-LIBRARY · VIEWED BY {viewer_name} · {today_tag}"

    with context.client.layout:
        dlg = ui.dialog().props('aria-modal="true" aria-label="Physical ID Card Inspector"')

    with dlg:
        with ui.column().classes(
            'items-center gap-3 p-2 bg-transparent shadow-none w-[min(92vw,500px)] max-w-[92vw]'
        ).props('data-testid="physical-id-modal" oncontextmenu="return false" ondragstart="return false"'):
            ui.html(f'<style>{PHYSICAL_ID_FLIP_CSS}</style>', sanitize=False)

            # 1. Compact Owner & Side Indicator Header
            with ui.row().classes(
                'items-center justify-between gap-2 w-[min(88vw,480px)] px-3.5 py-2 rounded-2xl '
                'bg-slate-900/95 text-white border border-white/15 sm:backdrop-blur-md shadow-lg flex-wrap'
            ):
                with ui.row().classes('items-center gap-2 min-w-0'):
                    ui.icon('verified_user', size='18px').classes('text-emerald-400 shrink-0')
                    title_txt = f"{owner_name}" + (f" · {inst_id}" if inst_id else "")
                    ui.label(title_txt).classes('text-xs sm:text-sm font-bold text-white truncate')

                ui.html(
                    f'<span id="{pill_dom_id}" style="font-size:12px;font-weight:800;letter-spacing:0.05em;'
                    f'padding:2px 10px;border-radius:9999px;background:rgba(99,102,241,0.3);'
                    f'border:1px solid rgba(165,180,252,0.45);color:#e0e7ff;">FRONT · Tap to flip</span>',
                    sanitize=False,
                )

            # 2. Solid 3D Extruded PVC Card Container
            card_container = ui.element('div').classes('w-full flex justify-center')

            def render_card():
                card_container.clear()
                front_inner = (
                    f'<canvas id="{front_canvas_id}" class="libre-id-canvas" aria-label="Physical ID front"></canvas>'
                    '<div class="libre-id-glare"></div>'
                    '<div class="libre-id-shield" oncontextmenu="return false" ondragstart="return false"></div>'
                    if state["has_front"]
                    else _placeholder_face_html("Front") + '<div class="libre-id-glare"></div>'
                )
                back_inner = (
                    f'<canvas id="{back_canvas_id}" class="libre-id-canvas" aria-label="Physical ID back"></canvas>'
                    '<div class="libre-id-glare"></div>'
                    '<div class="libre-id-shield" oncontextmenu="return false" ondragstart="return false"></div>'
                    if state["has_back"]
                    else _placeholder_face_html("Back") + '<div class="libre-id-glare"></div>'
                )
                flip_js = _clockwise_flip_js(scene_dom_id, card_dom_id, pill_dom_id)
                with card_container:
                    ui.html(
                        f'''
                        <div id="{scene_dom_id}" class="libre-id-scene" data-testid="physical-id-scene"
                             oncontextmenu="return false" ondragstart="return false">
                            <div class="libre-id-shadow"></div>
                            <div id="{card_dom_id}" class="libre-id-card" role="button" tabindex="0"
                                 data-testid="physical-id-flip-card" data-flip-turns="0"
                                 aria-label="Protected solid 3D physical ID card. Click or press Space to rotate clockwise between front and back."
                                 onclick="{flip_js}"
                                 onkeydown="if(event.key===' '||event.key==='Enter'){{event.preventDefault();{flip_js}}}else if((event.ctrlKey||event.metaKey)&&(event.key.toLowerCase()==='s'||event.key.toLowerCase()==='p')){{event.preventDefault();}}">
                                <div class="libre-id-face libre-id-face--front">{front_inner}</div>
                                <div class="libre-id-face libre-id-face--back">{back_inner}</div>
                                <div class="libre-id-edge libre-id-edge--left"></div>
                                <div class="libre-id-edge libre-id-edge--right"></div>
                                <div class="libre-id-edge libre-id-edge--top"></div>
                                <div class="libre-id-edge libre-id-edge--bottom"></div>
                            </div>
                        </div>
                        ''',
                        sanitize=False,
                    )

                ui.run_javascript(_bind_solid_3d_tilt_js(scene_dom_id, card_dom_id))

                if state["has_front"] and current_uid:
                    signed_front = sign_physical_id_view_url(target_user_id, "front", current_uid, ttl_seconds=90)
                    ui.run_javascript(_canvas_paint_js(front_canvas_id, signed_front, watermark_text))
                if state["has_back"] and current_uid:
                    signed_back = sign_physical_id_view_url(target_user_id, "back", current_uid, ttl_seconds=90)
                    ui.run_javascript(_canvas_paint_js(back_canvas_id, signed_back, watermark_text))

            render_card()

            # 3. Bottom Control Bar
            upload_tray = ui.column().classes(
                'w-[min(88vw,480px)] p-3.5 rounded-2xl bg-slate-900/95 border border-white/15 '
                'text-white shadow-2xl gap-2.5 sm:backdrop-blur-md'
            )
            upload_tray.set_visibility(False)

            with ui.row().classes('items-center justify-center gap-2 flex-wrap'):
                ui.button(
                    'Flip Card',
                    icon='flip',
                    on_click=lambda: ui.run_javascript(_clockwise_flip_js(scene_dom_id, card_dom_id, pill_dom_id)),
                ).props('unelevated rounded-xl color=indigo no-caps size=sm data-testid="physical-id-flip-btn"').classes(
                    'min-h-[38px] font-bold px-4 text-xs shadow-lg'
                )

                if can_upload:
                    def _toggle_upload():
                        state["show_upload"] = not state["show_upload"]
                        upload_tray.set_visibility(state["show_upload"])

                    ui.button(
                        'Upload / Update ID',
                        icon='upload_file',
                        on_click=_toggle_upload,
                    ).props('unelevated rounded-xl color=slate-8 no-caps size=sm data-testid="physical-id-upload-toggle"').classes(
                        'min-h-[38px] font-bold px-4 text-xs border border-white/20 text-white bg-slate-900/85 shadow-lg'
                    )

            ui.label('Protected View · Watermarked · Direct download & print disabled').classes(
                'text-xs font-medium text-slate-300 bg-slate-900/75 px-3 py-1 rounded-full border border-white/10'
            )

            if can_upload:
                with upload_tray:
                    ui.label('Upload Front & Back Physical ID (JPEG, PNG, WebP · Max 5 MB each)').classes(
                        'text-xs font-bold text-indigo-200'
                    )
                    with ui.row().classes('w-full gap-2.5 flex-col sm:flex-row'):
                        async def _upload_side(e, side: str):
                            fname, raw = await extract_upload_file(e)
                            if not raw:
                                ui.notify('Uploaded file is empty.', type='warning')
                                return
                            ok, msg, url = await async_save_user_physical_id(target_user_id, side, fname, raw)
                            if not ok or not url:
                                ui.notify(msg, type='negative')
                                return
                            kwargs = {'id_front_url': url} if side == 'front' else {'id_back_url': url}
                            await mongo_db.update_user_media(target_user_id, **kwargs)
                            state["has_front" if side == "front" else "has_back"] = True
                            render_card()
                            if side == 'back':
                                ui.run_javascript(
                                    f"setTimeout(()=>{{{_clockwise_flip_js(scene_dom_id, card_dom_id, pill_dom_id, force_back=True)}}}, 60);"
                                )
                            ui.notify(msg, type='positive')
                            if on_updated:
                                res = on_updated()
                                if hasattr(res, '__await__'):
                                    await res

                        ui.upload(
                            label='Upload Front ID',
                            auto_upload=True,
                            on_upload=lambda e: _upload_side(e, 'front'),
                        ).props('accept=".jpg,.jpeg,.png,.webp" flat bordered color=indigo').classes('flex-1 rounded-xl')

                        ui.upload(
                            label='Upload Back ID',
                            auto_upload=True,
                            on_upload=lambda e: _upload_side(e, 'back'),
                        ).props('accept=".jpg,.jpeg,.png,.webp" flat bordered color=indigo').classes('flex-1 rounded-xl')

    dlg.open()
