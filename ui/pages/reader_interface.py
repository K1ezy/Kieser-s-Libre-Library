import asyncio
from nicegui import ui, app
from pathlib import Path
import urllib.parse
import logging
from typing import Optional, Dict, Any

from core.config import settings
from core.utils.security_utils import is_valid_book_id

logger = logging.getLogger("READER_INTERFACE")

class BookReader:
    def __init__(
        self,
        book_id: str,
        current_page: int = 1,
        total_pages: int = 1,
        user_id: str = "guest",
        user_role: str = "student",
        saved_cfi: Optional[str] = None,
        theme: str = "light",
        font_size: int = 16,
        font_family: str = "sans",
        line_height: float = 1.65,
        highlight: Optional[str] = None,
        is_deep_linked: bool = False,
        book_doc: Optional[Dict[str, Any]] = None,
    ):
        self.book_id = str(book_id).strip()
        self.book_doc = book_doc
        self.current_page = max(1, current_page)
        self.total_pages = max(1, total_pages)
        self.user_id = user_id
        self.user_role = str(user_role or "student").lower()
        self.saved_cfi = saved_cfi
        self.theme = theme if theme in ('light', 'sepia', 'dark', 'black') else 'light'
        self.font_size = max(12, min(32, int(font_size)))
        self.font_family = font_family
        self.line_height = line_height
        self.highlight = (highlight or "").strip() or None
        self.is_deep_linked = is_deep_linked
        self.books_root = (settings.BASE_DIR / 'data' / 'books').resolve()
        self.book_path = None
        self.file_url = None
        self.file_type = None
        self.file_name = None
        self.error_msg = None
        self.pdf_iframe = None
        self.hud_label = None
        self.scroll_area = None
        self.content_container = None
        self.doc_card = None
        self.prose_toc_items: list[Dict[str, Any]] = []
        self.prose_slider = None
        self.prose_jump_back_page: Optional[int] = None
        self.prose_return_btn = None
        self._syncing_slider = False
        self.save_lock = asyncio.Lock()
        self._initial_saved = False
        self._viewed_native_pages: set[int] = set()

    async def record_native_view(self, page: int) -> None:
        """Count a native-document location only after it reaches the reader view."""
        if not self.user_id or page in self._viewed_native_pages:
            return
        self._viewed_native_pages.add(page)
        try:
            from core.services.user_telemetry import telemetry_engine
            await asyncio.to_thread(
                telemetry_engine.record_viewed_pages,
                self.user_id,
                self.book_id,
                self.total_pages,
                [page],
            )
        except Exception as err:
            self._viewed_native_pages.discard(page)
            logger.debug(f"Native page view recording skipped: {err}")

    def find_content_file(self) -> bool:
        """Security: Validates identifier and searches for supported format in book folder."""
        if not is_valid_book_id(self.book_id):
            self.error_msg = "Invalid book identifier format."
            return False

        candidate_path = (self.books_root / self.book_id).resolve()
        if candidate_path == self.books_root or not candidate_path.is_relative_to(self.books_root):
            self.error_msg = "Unauthorized document directory access."
            return False

        if candidate_path.exists() and candidate_path.is_dir():
            self.book_path = candidate_path
        else:
            # Multi-tier auto-resolution via book_doc (resolves MongoDB _id, UUID, or aliases)
            resolved_folder = None
            if self.book_doc:
                # 1. Check canonical ID aliases (id, book_id, folder_name)
                candidate_ids = [
                    self.book_doc.get("id"),
                    self.book_doc.get("book_id"),
                    self.book_doc.get("folder_name"),
                ]
                for cid in candidate_ids:
                    if cid and is_valid_book_id(str(cid)):
                        p = (self.books_root / str(cid)).resolve()
                        if p.exists() and p.is_dir() and p.is_relative_to(self.books_root) and p != self.books_root:
                            resolved_folder = p
                            self.book_id = str(cid)
                            break

                # 2. Check local_path or formats in book_doc
                if not resolved_folder:
                    raw_path = self.book_doc.get("local_path") or self.book_doc.get("file_path")
                    if raw_path and isinstance(raw_path, str):
                        norm = raw_path.replace("\\", "/")
                        if "data/books/" in norm:
                            sub = norm.split("data/books/", 1)[1]
                            candidate_file = (self.books_root / sub).resolve()
                            if candidate_file.is_file() and candidate_file.is_relative_to(self.books_root):
                                resolved_folder = candidate_file.parent
                                self.book_id = resolved_folder.name
                        if not resolved_folder:
                            rp = Path(raw_path)
                            if rp.is_file():
                                parent = rp.parent.resolve()
                                if parent.is_relative_to(self.books_root) and parent != self.books_root:
                                    resolved_folder = parent
                                    self.book_id = parent.name

                # 3. Check formats in book_doc
                if not resolved_folder:
                    formats = self.book_doc.get("formats") or {}
                    for fmt_url in formats.values():
                        if isinstance(fmt_url, str) and "/static_books/" in fmt_url:
                            sub = fmt_url.split("/static_books/", 1)[1]
                            candidate_file = (self.books_root / sub).resolve()
                            if candidate_file.is_file() and candidate_file.is_relative_to(self.books_root):
                                resolved_folder = candidate_file.parent
                                self.book_id = resolved_folder.name
                                break
                            # Also check if the folder part under /static_books/ exists
                            folder_part = sub.split("/")[0] if "/" in sub else sub
                            if folder_part and is_valid_book_id(folder_part):
                                candidate_dir = (self.books_root / folder_part).resolve()
                                if candidate_dir.is_dir() and candidate_dir.is_relative_to(self.books_root) and candidate_dir != self.books_root:
                                    resolved_folder = candidate_dir
                                    self.book_id = folder_part
                                    break

                # 4. Check title slug
                if not resolved_folder and self.book_doc.get("title"):
                    from core.ai_engine.rag_pipeline import _slugify
                    t_slug = _slugify(self.book_doc.get("title", ""))
                    if t_slug and len(t_slug) >= 4:
                        for folder in self.books_root.iterdir():
                            if folder.is_dir():
                                f_slug = _slugify(folder.name)
                                if t_slug in f_slug or f_slug in t_slug:
                                    resolved_folder = folder
                                    self.book_id = folder.name
                                    break

            if resolved_folder and resolved_folder.exists() and resolved_folder.is_dir():
                self.book_path = resolved_folder
            else:
                self.book_path = candidate_path
                self.error_msg = f"Book folder not found on disk: {self.book_id}"
                return False

        files = sorted([f for f in self.book_path.iterdir() if f.is_file()])

        # 1. PDF
        for f in files:
            if f.suffix.lower() == '.pdf':
                self.file_name = f.name
                safe_name = urllib.parse.quote(f.name)
                self.file_url = f'/static_books/{self.book_id}/{safe_name}'
                self.file_type = 'pdf'
                return True

        # 2. EPUB
        for f in files:
            if f.suffix.lower() == '.epub':
                self.file_name = f.name
                safe_name = urllib.parse.quote(f.name)
                self.file_url = f'/static_books/{self.book_id}/{safe_name}'
                self.file_type = 'epub'
                return True

        # 3. DOCX
        for f in files:
            if f.suffix.lower() == '.docx':
                self.file_name = f.name
                safe_name = urllib.parse.quote(f.name)
                self.file_url = f'/static_books/{self.book_id}/{safe_name}'
                self.file_type = 'docx'
                return True

        # 4. PPTX
        for f in files:
            if f.suffix.lower() in ('.pptx', '.ppt'):
                self.file_name = f.name
                safe_name = urllib.parse.quote(f.name)
                self.file_url = f'/static_books/{self.book_id}/{safe_name}'
                self.file_type = 'pptx'
                return True

        # 5. TXT / MD
        for f in files:
            if f.suffix.lower() in ['.txt', '.md']:
                self.file_name = f.name
                safe_name = urllib.parse.quote(f.name)
                self.file_url = f'/static_books/{self.book_id}/{safe_name}'
                self.file_type = 'text'
                return True

        self.error_msg = "No readable file format found in book folder."
        return False

    async def save_progress(self, new_page: int, cfi: Optional[str] = None):
        """Asynchronously persists reading coordinate without interrupting the user."""
        new_page = max(1, min(self.total_pages, new_page))
        if new_page == self.current_page and self._initial_saved and not cfi:
            return
        self._initial_saved = True
        self.current_page = new_page
        if cfi:
            self.saved_cfi = cfi

        pct_val = round((new_page / max(self.total_pages, 1)) * 100.0, 1)
        status = 'completed' if (new_page >= self.total_pages and self.total_pages > 1) else 'reading'

        hud_text = f"Page {new_page} of {self.total_pages} ({pct_val:.0f}%)"
        if self.hud_label:
            self.hud_label.set_text(hud_text)
        if self.prose_slider is not None:
            self._syncing_slider = True
            try:
                self.prose_slider.set_value(new_page)
            finally:
                self._syncing_slider = False

        # Live HUD update via DOM
        ui.run_javascript(f'''
            const hud = document.getElementById("reader-hud-text");
            if (hud) {{
                hud.innerText = "{hud_text}";
            }}
        ''')

        async with self.save_lock:
            try:
                from core.database.mongo_manager import mongo_db
                await mongo_db.update_book_reading_status(self.book_id, status)
                if self.user_id:
                    await mongo_db.progress.save_reading_progress(
                        user_id=self.user_id,
                        book_id=self.book_id,
                        current_page=new_page,
                        total_pages=self.total_pages,
                        status=status,
                        cfi=self.saved_cfi
                    )
            except Exception as e:
                logger.error(f"Save progress error: {e}")

    async def step_page(self, delta: int):
        """Advances or rewinds reading position by delta and syncs display."""
        action = 'next' if delta > 0 else 'prev'
        if self.file_type == 'epub':
            # Authoritative reader navigation: send command into EPUB viewer
            ui.run_javascript(f'''
                const frame = document.getElementById("reader-epub-frame");
                if (frame && frame.contentWindow) {{
                    frame.contentWindow.postMessage({{ type: "READER_NAVIGATE", action: "{action}" }}, "*");
                }}
            ''')
            return
        elif self.file_type == 'pdf':
            # Authoritative reader navigation: send command into PDF.js viewer
            ui.run_javascript(f'''
                const frame = document.getElementById("reader-pdf-frame");
                if (frame && frame.contentWindow) {{
                    frame.contentWindow.postMessage({{ type: "READER_NAVIGATE", action: "{action}" }}, "*");
                }}
            ''')
            return

        new_p = max(1, min(self.total_pages, self.current_page + delta))
        if new_p != self.current_page:
            await self.jump_to_page(new_p, record_history=False)

    async def jump_to_page(
        self,
        target_page: int,
        anchor_id: Optional[str] = None,
        record_history: bool = True,
    ) -> None:
        """Jump directly to a page/slide or section anchor for native prose documents."""
        clamped = max(1, min(self.total_pages, int(target_page)))
        if record_history and abs(clamped - self.current_page) >= 5:
            self.prose_jump_back_page = self.current_page
            if self.prose_return_btn is not None:
                self.prose_return_btn.set_text(f'↩ Return to p. {self.prose_jump_back_page}')
                self.prose_return_btn.set_visibility(True)
        await self.save_progress(clamped)
        await self.record_native_view(clamped)
        if anchor_id:
            ui.run_javascript(
                f'const targetEl = document.getElementById({anchor_id!r});'
                'if (targetEl) targetEl.scrollIntoView({ behavior: "auto", block: "start" });'
            )
        elif self.file_type in ('docx', 'pptx', 'text') and self.scroll_area and self.total_pages > 1:
            target_pct = (clamped - 1) / (self.total_pages - 1)
            self.scroll_area.scroll_to(percent=target_pct)

    async def handle_scroll(self, e):
        """Calculates page position using normalized scroll ratio: scroll_y / max_scroll_y."""
        pct = getattr(e, 'vertical_percentage', None)
        if pct is not None:
            calculated_p = max(1, min(self.total_pages, round(pct * (self.total_pages - 1)) + 1))
            await self.record_native_view(calculated_p)
            if calculated_p != self.current_page:
                await self.save_progress(calculated_p)

    def get_prose_theme_classes(self):
        """Returns container styling and background colors based on active theme."""
        if self.theme == 'sepia':
            return 'bg-[#fbf0d9] text-[#3d2f1d] border-[#d9c8af]', '#f4ecd8'
        elif self.theme == 'dark':
            return 'bg-[#1e293b] text-[#e2e8f0] border-slate-700', '#0f172a'
        elif self.theme == 'black':
            return 'bg-[#09090b] text-[#d1d5db] border-zinc-800', '#000000'
        return 'bg-white text-slate-800 border-slate-200', '#f8fafc'

    async def update_prose_theme(self, new_theme: str):
        """Updates theme for native document formats and persists preference."""
        self.theme = new_theme
        if self.user_id:
            try:
                from core.database.mongo_manager import mongo_db
                await mongo_db.save_reader_preferences(self.user_id, {"theme": new_theme})
                await mongo_db.progress.save_reading_progress(
                    user_id=self.user_id,
                    book_id=self.book_id,
                    current_page=self.current_page,
                    total_pages=self.total_pages,
                    status='reading',
                    theme=new_theme
                )
            except Exception:
                pass
        
        card_cls, bg_color = self.get_prose_theme_classes()
        ui.run_javascript(f'''
            const container = document.getElementById("reader-content-container");
            if (container) container.style.backgroundColor = "{bg_color}";
            const card = document.getElementById("prose-card-container");
            if (card) {{
                card.className = "w-full h-full p-4 sm:p-8 md:p-16 max-w-4xl shadow-sm sm:rounded-2xl sm:my-4 border transition-colors {card_cls}";
            }}
        ''')

    async def update_prose_font_size(self, delta: int):
        """Adjusts font size for native document formats."""
        self.font_size = max(12, min(32, self.font_size + delta))
        if self.user_id:
            try:
                from core.database.mongo_manager import mongo_db
                await mongo_db.save_reader_preferences(self.user_id, {"font_size": self.font_size})
            except Exception:
                pass
        ui.run_javascript(f'''
            const card = document.getElementById("prose-card-container");
            if (card) {{
                card.style.fontSize = "{self.font_size}px";
            }}
            const fontLabel = document.getElementById("prose-font-size-label");
            if (fontLabel) fontLabel.innerText = "{self.font_size}px";
        ''')

    def prose_font_css(self) -> str:
        """Maps the stored font_family preference to a concrete CSS font stack."""
        fam = str(self.font_family or 'serif').lower()
        if fam in ('sans', 'sans-serif', 'inter'):
            return "'Inter', system-ui, -apple-system, sans-serif"
        if fam in ('mono', 'monospace'):
            return "'JetBrains Mono', ui-monospace, 'Courier New', monospace"
        return "'Merriweather', Georgia, 'Times New Roman', serif"

    async def update_prose_line_height(self, delta: float):
        """Adjusts line spacing for native document formats and persists the preference."""
        self.line_height = round(max(1.3, min(2.4, float(self.line_height) + delta)), 2)
        if self.user_id:
            try:
                from core.database.mongo_manager import mongo_db
                await mongo_db.save_reader_preferences(self.user_id, {"line_height": self.line_height})
            except Exception:
                pass
        ui.run_javascript(f'''
            const card = document.getElementById("prose-card-container");
            if (card) card.style.setProperty("--reader-lh", "{self.line_height}");
            const lhLabel = document.getElementById("prose-line-height-label");
            if (lhLabel) lhLabel.innerText = "{self.line_height:.2f}";
        ''')

    async def update_prose_font_family(self, family: str):
        """Switches the prose font family (serif / sans) and persists the preference."""
        self.font_family = family if family in ('serif', 'sans', 'mono') else 'serif'
        if self.user_id:
            try:
                from core.database.mongo_manager import mongo_db
                await mongo_db.save_reader_preferences(self.user_id, {"font_family": self.font_family})
            except Exception:
                pass
        font_css = self.prose_font_css()
        ui.run_javascript(f'''
            const card = document.getElementById("prose-card-container");
            if (card) card.style.setProperty("--reader-font", "{font_css}");
        ''')

    async def build_ui(self):
        if not self.book_doc:
            try:
                from core.database.mongo_manager import mongo_db
                self.book_doc = await mongo_db.get_book_details(self.book_id)
            except Exception:
                pass
        found = self.find_content_file()
        card_cls, container_bg = self.get_prose_theme_classes()

        # HTML Head Bridge: Live HUD synchronization, theme bridging, & keyboard routing
        ui.add_head_html('''
        <script>
        (function() {
            window.__libreFocusReader = function() {
                const frame = document.getElementById('reader-epub-frame') || document.getElementById('reader-pdf-frame');
                if (frame && frame.contentWindow) {
                    try {
                        frame.focus({ preventScroll: true });
                        frame.contentWindow.focus();
                        frame.contentWindow.postMessage({ type: 'READER_FOCUS' }, '*');
                    } catch (_) {}
                    return true;
                }
                const target = document.getElementById('prose-card-container') || document.getElementById('reader-content-container');
                if (target) {
                    target.setAttribute('tabindex', '-1');
                    target.focus({ preventScroll: true });
                    return true;
                }
                return false;
            };

            window.__libreReaderStep = function(delta) {
                const action = delta > 0 ? 'next' : 'prev';
                return window.__libreReaderAction(action);
            };

            window.__libreReaderAction = function(action, payload) {
                const frame = document.getElementById('reader-epub-frame') || document.getElementById('reader-pdf-frame');
                if (frame && frame.contentWindow) {
                    frame.contentWindow.postMessage(Object.assign({ type: 'READER_NAVIGATE', action: action }, payload || {}), '*');
                    return true;
                }
                return false;
            };

            if (window.__libreReaderBridgeInstalled) return;
            window.__libreReaderBridgeInstalled = true;

            // Listen for authoritative reader theme events from iframe (EPUB or PDF)
            window.addEventListener('message', function(event) {
                if (!event.data) return;
                if (event.data.type === 'LIBRE_READER_THEME_CHANGE') {
                    const theme = event.data.theme;
                    const container = document.getElementById('reader-content-container');
                    if (container) {
                        if (theme === 'sepia') {
                            container.style.backgroundColor = '#f4ecd8';
                        } else if (theme === 'dark') {
                            container.style.backgroundColor = '#0f172a';
                        } else if (theme === 'black') {
                            container.style.backgroundColor = '#000000';
                        } else {
                            container.style.backgroundColor = '#f8fafc';
                        }
                    }
                }
            });

            // Keyboard navigation forwarder on parent window (routes to active EPUB, PDF, or prose reader)
            document.addEventListener('keydown', function(event) {
                if (event.target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName) || event.target.isContentEditable)) return;
                if (event.key === 'ArrowRight' || event.key === 'PageDown') {
                    if (window.__libreReaderStep(1)) event.preventDefault();
                } else if (event.key === 'ArrowLeft' || event.key === 'PageUp') {
                    if (window.__libreReaderStep(-1)) event.preventDefault();
                } else if (event.key === 'Home') {
                    if (window.__libreReaderAction('first')) event.preventDefault();
                } else if (event.key === 'End') {
                    if (window.__libreReaderAction('last')) event.preventDefault();
                } else if (event.key === 'g' || event.key === 'G') {
                    if (window.__libreReaderAction('open_jump')) event.preventDefault();
                } else if (event.key === 'c' || event.key === 'C') {
                    if (window.__libreReaderAction('toggle_toc')) event.preventDefault();
                }
            });

            // Click-to-bind focus + mouse Back/Forward side buttons (buttons 3 & 4) on PC
            document.addEventListener('pointerdown', function(event) {
                const container = document.getElementById('reader-content-container');
                if (!container || !container.contains(event.target)) return;
                if (event.target && (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON', 'A'].includes(event.target.tagName) || event.target.isContentEditable)) return;
                window.__libreFocusReader();
            }, true);

            document.addEventListener('mouseup', function(event) {
                if (event.button === 3) {
                    if (window.__libreReaderStep(-1)) event.preventDefault();
                } else if (event.button === 4) {
                    if (window.__libreReaderStep(1)) event.preventDefault();
                }
            });

            // Auto-bind focus to the book surface on initial load
            const bindInitialFocus = function() {
                const frame = document.getElementById('reader-epub-frame') || document.getElementById('reader-pdf-frame');
                if (frame) {
                    frame.addEventListener('load', function() { window.__libreFocusReader(); }, { once: true });
                }
                setTimeout(function() { window.__libreFocusReader(); }, 180);
            };
            if (document.readyState === 'loading') {
                document.addEventListener('DOMContentLoaded', bindInitialFocus, { once: true });
            } else {
                bindInitialFocus();
            }
            // Mobile Tap-to-toggle HUD on parent window
            window.toggleReaderHUD = function() {
                const h = document.getElementById('reader-top-header');
                if (h) {
                    h.classList.toggle('-translate-y-full');
                }
            };
        })();
        </script>
        ''')

        # Immersive (distraction-free) reading mode: hides all chrome for a full-bleed page.
        # Works for every format — toolbar button, Esc, center-tap on prose, and a center-tap
        # forwarded from the PDF/EPUB viewers (cross-frame taps can't reach the parent directly).
        ui.add_head_html('''
        <style>
            body.reader-immersive #reader-top-header { transform: translateY(-110%) !important; }
            body.reader-immersive #prose-bottom-nav { transform: translateY(110%) !important; }
            body.reader-immersive #reader-deeplink-banner { display: none !important; }
            body.reader-immersive #reader-content-container { height: 100dvh !important; }
            body.reader-immersive .q-page-container { padding-top: 0 !important; }
            #reader-immersive-exit {
                position: fixed;
                z-index: 60;
                top: max(10px, env(safe-area-inset-top, 10px));
                right: 12px;
                display: none;
                align-items: center;
                gap: 6px;
                padding: 7px 14px;
                border-radius: 9999px;
                background: rgba(15, 23, 42, 0.88);
                color: #ffffff;
                font-size: 12px;
                font-weight: 700;
                border: 1px solid rgba(255, 255, 255, 0.16);
                box-shadow: 0 8px 20px rgba(0, 0, 0, 0.3);
                cursor: pointer;
                -webkit-backdrop-filter: blur(8px);
                backdrop-filter: blur(8px);
                transition: opacity 0.2s ease;
                -webkit-tap-highlight-color: transparent;
            }
            body.reader-immersive #reader-immersive-exit { display: inline-flex; }
            @media (hover: none) and (pointer: coarse) {
                body.reader-immersive #reader-immersive-exit { opacity: 0.5; }
                body.reader-immersive #reader-immersive-exit:active { opacity: 1; }
            }

            /* Reader typography preferences for native prose (DOCX/PPTX/TXT): font family and
               line height are driven by CSS variables so the controls below update them live. */
            #prose-card-container *:not(code):not(pre):not(.material-icons):not(.q-icon) {
                font-family: var(--reader-font, 'Merriweather', Georgia, serif) !important;
            }
            #prose-card-container { line-height: var(--reader-lh, 1.65); }
            #prose-card-container p,
            #prose-card-container li,
            #prose-card-container .nicegui-markdown p,
            #prose-card-container .nicegui-markdown li {
                line-height: var(--reader-lh, 1.65) !important;
            }
        </style>
        <script>
        (function() {
            function ensureExitPill() {
                if (document.getElementById('reader-immersive-exit')) return;
                const pill = document.createElement('div');
                pill.id = 'reader-immersive-exit';
                pill.innerHTML = '<span style="font-size:14px;line-height:1">\\u2922</span><span>Exit immersive</span>';
                pill.addEventListener('click', function() { window.LibreImmersive.set(false); });
                document.body.appendChild(pill);
            }
            window.LibreImmersive = {
                active: false,
                set: function(on) {
                    this.active = !!on;
                    document.body.classList.toggle('reader-immersive', this.active);
                    const frame = document.getElementById('reader-epub-frame') || document.getElementById('reader-pdf-frame');
                    if (frame && frame.contentWindow) {
                        try { frame.contentWindow.postMessage({ type: 'READER_IMMERSIVE', active: this.active }, '*'); } catch (_) {}
                    }
                    ensureExitPill();
                },
                toggle: function() { this.set(!this.active); }
            };

            // Center-tap forwarded from a PDF/EPUB viewer iframe toggles chrome.
            window.addEventListener('message', function(e) {
                if (e && e.data && e.data.type === 'READER_TOGGLE_CHROME') {
                    window.LibreImmersive.toggle();
                }
            });

            // Esc exits immersive mode.
            document.addEventListener('keydown', function(e) {
                if (e.key === 'Escape' && window.LibreImmersive.active) {
                    window.LibreImmersive.set(false);
                }
            });

            // Center-tap toggle for parent-owned prose formats (DOCX/PPTX/TXT scroll area).
            // Iframe formats forward their own center-tap via postMessage above.
            let _ts = null;
            document.addEventListener('touchstart', function(e) {
                const c = document.getElementById('reader-content-container');
                if (!c || !c.contains(e.target) ||
                    document.getElementById('reader-pdf-frame') ||
                    document.getElementById('reader-epub-frame') ||
                    e.touches.length !== 1) { _ts = null; return; }
                const t = e.touches[0];
                _ts = { x: t.clientX, y: t.clientY, time: Date.now() };
            }, { passive: true });
            document.addEventListener('touchend', function(e) {
                if (!_ts) return;
                const t = e.changedTouches[0];
                const dx = Math.abs(t.clientX - _ts.x);
                const dy = Math.abs(t.clientY - _ts.y);
                const dt = Date.now() - _ts.time;
                _ts = null;
                if (dx >= 12 || dy >= 12 || dt >= 300) return;
                const sel = window.getSelection();
                if (sel && !sel.isCollapsed) return;
                const w = window.innerWidth;
                if (t.clientX > w * 0.2 && t.clientX < w * 0.8) {
                    window.LibreImmersive.toggle();
                }
            }, { passive: true });

            if (document.readyState === 'loading') {
                document.addEventListener('DOMContentLoaded', ensureExitPill);
            } else {
                ensureExitPill();
            }
        })();
        </script>
        ''')

        # Fluid Non-Overlapping Header with Live HUD & Mobile Tap-to-Toggle
        with ui.header().classes(
            'bg-white/95 backdrop-blur-md border-b border-slate-200 text-slate-800 '
            'libre-reader-toolbar min-h-[3.5rem] h-[calc(3.5rem+env(safe-area-inset-top,0px))] pt-[env(safe-area-inset-top,0px)] '
            'items-center px-2 sm:px-4 z-50 shadow-sm transition-transform duration-200'
        ).props('id=reader-top-header'):
            with ui.row().classes('w-full items-center justify-between flex-nowrap gap-1 sm:gap-2'):
                with ui.row().classes('items-center gap-2 flex-1 min-w-0 flex-nowrap relative z-10'):
                    ui.button(icon='arrow_back', on_click=lambda: ui.navigate.to('/books')) \
                        .props('flat round dense color=indigo size=md data-libre-nav="/books" aria-label="Back to Library"') \
                        .tooltip('Back to Library').classes('min-w-[44px] min-h-[44px] shrink-0')
                    title = (self.book_doc or {}).get('title') or self.file_name or 'Reading Mode'
                    ui.label(title).classes('font-bold text-sm text-slate-900 truncate min-w-0')

                # Right: Actions grouped (compact overflow menu on <md to guarantee zero overlap on 320px+ phones)
                with ui.row().classes('items-center gap-2 shrink-0 flex-nowrap'):
                    # Appearance & Contents Menus for native documents (DOCX, PPTX, TXT)
                    if self.file_type in ('docx', 'pptx', 'text'):
                        ui.button(
                            icon='toc',
                            on_click=lambda: self._open_prose_toc_dialog(),
                        ).props('flat round dense color=indigo size=sm aria-label="Table of Contents"').classes('min-w-[44px] min-h-[44px] shrink-0').tooltip('Table of Contents')

                        with ui.button(icon='palette').props('flat round dense color=indigo size=sm aria-label="Appearance & Themes"').classes('libre-touch-target').tooltip('Appearance & Themes'):
                            with ui.menu().classes('p-3 rounded-2xl shadow-xl border border-slate-200 bg-white min-w-[220px]'):
                                ui.label('READING THEME').classes('text-xs font-bold text-slate-600 uppercase tracking-wider mb-2')
                                with ui.row().classes('gap-1.5 mb-3'):
                                    ui.button('Light', on_click=lambda: self.update_prose_theme('light')).props('dense size=xs color=grey-3 text-color=dark')
                                    ui.button('Sepia', on_click=lambda: self.update_prose_theme('sepia')).props('dense size=xs color=amber-2 text-color=brown-9')
                                    ui.button('Dark', on_click=lambda: self.update_prose_theme('dark')).props('dense size=xs color=blue-grey-9 text-color=white')
                                    ui.button('Black', on_click=lambda: self.update_prose_theme('black')).props('dense size=xs color=dark text-color=white')
                                
                                ui.separator().classes('my-2')
                                ui.label('TEXT SIZE').classes('text-xs font-bold text-slate-600 uppercase tracking-wider mb-1')
                                with ui.row().classes('items-center justify-between'):
                                    ui.button('A-', on_click=lambda: self.update_prose_font_size(-2)).props('dense outline size=xs color=indigo')
                                    ui.label(f'{self.font_size}px').props('id=prose-font-size-label').classes('font-bold text-xs text-slate-700 font-mono')
                                    ui.button('A+', on_click=lambda: self.update_prose_font_size(2)).props('dense outline size=xs color=indigo')

                                ui.separator().classes('my-2')
                                ui.label('FONT').classes('text-xs font-bold text-slate-600 uppercase tracking-wider mb-1')
                                with ui.row().classes('gap-1.5'):
                                    ui.button('Serif', on_click=lambda: self.update_prose_font_family('serif')).props('dense size=xs color=grey-3 text-color=dark').classes('font-serif')
                                    ui.button('Sans', on_click=lambda: self.update_prose_font_family('sans')).props('dense size=xs color=grey-3 text-color=dark')

                                ui.separator().classes('my-2')
                                ui.label('LINE SPACING').classes('text-xs font-bold text-slate-600 uppercase tracking-wider mb-1')
                                with ui.row().classes('items-center justify-between'):
                                    ui.button(icon='density_small', on_click=lambda: self.update_prose_line_height(-0.15)).props('dense outline size=xs color=indigo aria-label="Tighter"').tooltip('Tighter')
                                    ui.label(f'{self.line_height:.2f}').props('id=prose-line-height-label').classes('font-bold text-xs text-slate-700 font-mono')
                                    ui.button(icon='density_large', on_click=lambda: self.update_prose_line_height(0.15)).props('dense outline size=xs color=indigo aria-label="Looser"').tooltip('Looser')

                    # Phase 10 QoL: Jump to last highlight & Export annotations
                    async def jump_to_last_highlight():
                        from core.database.mongo_manager import mongo_db as _mdb
                        uid = app.storage.user.get('user_id')
                        if not uid:
                            ui.notify('Sign in to access your highlights.', type='info')
                            return
                        anns = await _mdb.get_book_annotations(uid, self.book_id)
                        if not anns:
                            ui.notify('No highlights saved for this book yet.', type='info')
                            return
                        latest = anns[0]
                        target_page = latest.get('page_number')
                        target_cfi = latest.get('cfi')
                        if target_page:
                            ui.navigate.to(f"/read/{self.book_id}?page={int(target_page)}")
                        elif target_cfi:
                            ui.navigate.to(f"/read/{self.book_id}?cfi={urllib.parse.quote(str(target_cfi))}")
                        else:
                            ui.notify('Latest highlight has no page anchor.', type='info')

                    async def export_annotations_md():
                        from core.database.mongo_manager import mongo_db as _mdb
                        uid = app.storage.user.get('user_id')
                        if not uid:
                            ui.notify('Sign in to export your annotations.', type='info')
                            return
                        anns = await _mdb.get_book_annotations(uid, self.book_id)
                        if not anns:
                            ui.notify('No annotations to export for this book yet.', type='info')
                            return
                        doc_title = (
                            (self.book_doc.get('title') if isinstance(self.book_doc, dict) else None)
                            or self.file_name
                            or 'Document'
                        )
                        md_text = _mdb.generate_annotations_markdown(anns, book_title=doc_title)
                        safe_slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in doc_title)[:48]
                        ui.download(md_text.encode('utf-8'), filename=f"{safe_slug}-annotations.md")
                        ui.notify(f'Exported {len(anns)} annotation(s) as Markdown.', type='positive')

                    # Desktop inline actions (md+)
                    with ui.row().classes('hidden md:flex items-center gap-1.5 flex-nowrap'):
                        ui.button(icon='bookmark', on_click=jump_to_last_highlight) \
                            .props('flat round dense color=amber-8 size=md aria-label="Jump to last highlight"') \
                            .tooltip('Jump to last highlight')
                        ui.button(icon='ios_share', on_click=export_annotations_md) \
                            .props('flat round dense color=indigo size=md aria-label="Export annotations as Markdown"') \
                            .tooltip('Export annotations (Markdown)')

                        if self.user_role in ('admin', 'librarian') and self.file_url:
                            ui.button(icon='download', on_click=lambda: ui.download(self.file_url)) \
                                .props('flat round dense color=indigo size=md aria-label="Librarian Export / Download"').tooltip('Librarian Export / Download')
                        else:
                            with ui.element('div').classes('flex items-center gap-1 px-2.5 py-1 rounded-xl bg-slate-100 text-slate-500 text-xs font-bold border border-slate-200').tooltip('Read-Only Copyright Protection (SRS NFR 18)'):
                                ui.icon('lock', size='13px').classes('text-slate-600')
                                ui.label('Read-Only')
                        ui.button(icon='chrome_reader_mode', on_click=lambda: ui.run_javascript('window.LibreImmersive && window.LibreImmersive.toggle()')) \
                            .props('flat round dense color=grey-7 size=md aria-label="Immersive Mode — hide toolbars (tap center / Esc to restore)"').tooltip('Immersive Mode — hide toolbars (tap center / Esc to restore)')
                        ui.button(icon='fullscreen', on_click=lambda: ui.run_javascript('if(document.fullscreenElement){document.exitFullscreen()}else{document.documentElement.requestFullscreen()}')) \
                            .props('flat round dense color=grey-7 size=md aria-label="Toggle Fullscreen"').tooltip('Toggle Fullscreen')

                    # Handheld overflow menu (<md): keeps reader top bar clean with zero button overlap
                    with ui.button(icon='more_vert') \
                        .props('flat round dense color=grey-8 size=md aria-label="Reader options"') \
                        .classes('md:hidden min-w-[44px] min-h-[44px] shrink-0'):
                        with ui.menu().props('anchor="bottom right" self="top right" transition-show="jump-down" transition-hide="jump-up" transition-duration="160"').classes(
                            'surface-card rounded-2xl border border-slate-200 shadow-2xl p-1.5 min-w-[210px]'
                        ):
                            ui.menu_item('Jump to Last Highlight', on_click=jump_to_last_highlight).classes('rounded-xl text-xs font-semibold')
                            ui.menu_item('Export Annotations (Markdown)', on_click=export_annotations_md).classes('rounded-xl text-xs font-semibold')
                            if self.user_role in ('admin', 'librarian') and self.file_url:
                                ui.menu_item('Download File', on_click=lambda: ui.download(self.file_url)).classes('rounded-xl text-xs font-semibold')
                            ui.menu_item('Immersive Mode', on_click=lambda: ui.run_javascript('window.LibreImmersive && window.LibreImmersive.toggle()')).classes('rounded-xl text-xs font-semibold')
                            ui.menu_item('Toggle Fullscreen', on_click=lambda: ui.run_javascript('if(document.fullscreenElement){document.exitFullscreen()}else{document.documentElement.requestFullscreen()}')).classes('rounded-xl text-xs font-semibold')

        if self.is_deep_linked:
            with ui.row().props('id=reader-deeplink-banner').classes('w-full items-center justify-between bg-sky-950 text-sky-100 px-3 sm:px-4 py-1.5 border-b border-sky-800 text-xs shrink-0 z-40 gap-2 shadow-sm'):
                with ui.row().classes('items-center gap-1.5 min-w-0'):
                    ui.icon('auto_stories', size='15px').classes('text-sky-300 shrink-0')
                    loc_desc = f"Page {self.current_page}" if self.current_page else ("EPUB Section" if self.saved_cfi else "Cited Passage")
                    ui.label(f"📖 Opened via TARS AI Citation — Jumped directly to {loc_desc}").classes('font-semibold text-sky-200 truncate')
                if self.highlight:
                    quote_snip = f'"{self.highlight[:35]}..."' if len(self.highlight) > 35 else f'"{self.highlight}"'
                    ui.badge(f"Key quote: {quote_snip}", color="amber").classes('text-xs hidden sm:inline-flex')

        with ui.column().props('id=reader-content-container tabindex="-1"').classes('libre-reader-viewport w-full pb-[env(safe-area-inset-bottom,0px)] p-0 m-0 items-center justify-center overflow-hidden transition-colors outline-none').style(f'background-color: {container_bg}'):
            if not found:
                with ui.card().classes('items-center text-center p-6 sm:p-8 bg-white shadow-xl rounded-2xl sm:rounded-3xl border-l-4 border-rose-500 w-[calc(100vw-2rem)] max-w-md mx-4'):
                    ui.icon('error_outline', size='3.5em').classes('text-rose-500 mb-2')
                    ui.label("Document Unavailable").classes('text-base sm:text-lg font-bold text-slate-900')
                    ui.label(self.error_msg).classes('text-xs text-rose-500 font-mono mt-1 break-words')
                    ui.button('Back to Collection', on_click=lambda: ui.navigate.to('/books')).props('unelevated rounded color=indigo size=sm font-bold').classes('mt-4')

            elif self.file_type == 'pdf':
                encoded_highlight = f"&highlight={urllib.parse.quote(self.highlight)}" if self.highlight else ""
                viewer_path = (
                    f"/static/pdf-viewer/index.html?v=2.1.2&file={self.file_url}"
                    f"&book_id={self.book_id}"
                    f"&page={self.current_page}&total={self.total_pages}{encoded_highlight}"
                )
                self.pdf_iframe = ui.element('iframe').props(
                    f'id="reader-pdf-frame" src="{viewer_path}" frameborder="0"'
                ).classes('w-full h-full border-none bg-transparent')

            elif self.file_type == 'epub':
                quoted_cfi = urllib.parse.quote(self.saved_cfi) if self.saved_cfi else ""
                viewer_path = (
                    f"/static/epub-viewer/index.html?v=2.1.3&file={self.file_url}"
                    f"&book_id={self.book_id}"
                    f"&cfi={quoted_cfi}&page={self.current_page}&total={self.total_pages}"
                )
                ui.element('iframe').props(
                    f'id="reader-epub-frame" src="{viewer_path}" frameborder="0"'
                ).classes('w-full h-full border-none bg-transparent')

            elif self.file_type == 'docx':
                try:
                    import docx
                    file_path = self.book_path / self.file_name
                    doc = await asyncio.to_thread(docx.Document, file_path)
                    non_empty = [p for p in doc.paragraphs if p.text.strip()]
                    total_paras = max(1, len(non_empty))
                    self.prose_toc_items = []
                    self.scroll_area = ui.scroll_area().props('id=prose-card-container').classes(f'w-full flex-1 p-4 sm:p-8 md:p-16 max-w-4xl shadow-sm sm:rounded-2xl sm:my-4 border transition-colors {card_cls}').style(f'font-size: {self.font_size}px; --reader-font: {self.prose_font_css()}; --reader-lh: {self.line_height};')
                    self.scroll_area.on_scroll(self.handle_scroll)
                    with self.scroll_area:
                        ui.label(f"Document: {self.file_name}").classes('text-xl sm:text-2xl font-bold mb-4 sm:mb-6 break-words')
                        for idx, para in enumerate(non_empty):
                            style_name = str(getattr(getattr(para, 'style', None), 'name', '') or '')
                            is_heading = style_name.lower().startswith('heading')
                            lbl = ui.label(para.text).classes(
                                ('text-lg font-bold mt-4 mb-2 break-words' if is_heading else 'font-serif mb-3 leading-relaxed break-words opacity-95')
                            )
                            if is_heading:
                                anchor = f'prose-anchor-{idx + 1}'
                                lbl.props(f'id={anchor}')
                                est_page = max(1, min(self.total_pages, round((idx / total_paras) * (self.total_pages - 1)) + 1))
                                self.prose_toc_items.append({'label': para.text.strip()[:72], 'page': est_page, 'anchor_id': anchor})

                    if self.current_page > 1 and self.total_pages > 1:
                        target_pct = (self.current_page - 1) / (self.total_pages - 1)
                        ui.timer(0.4, lambda: self.scroll_area.scroll_to(percent=target_pct), once=True)
                except Exception as e:
                    ui.notify(f"Error reading DOCX: {e}", type='negative')

            elif self.file_type == 'pptx':
                try:
                    from pptx import Presentation
                    file_path = self.book_path / self.file_name
                    prs = await asyncio.to_thread(Presentation, file_path)
                    slides = list(prs.slides)
                    if slides:
                        self.total_pages = max(1, len(slides))
                        self.current_page = max(1, min(self.current_page, self.total_pages))
                    self.prose_toc_items = []
                    self.scroll_area = ui.scroll_area().props('id=prose-card-container').classes(f'w-full flex-1 p-3 sm:p-8 md:p-16 max-w-5xl shadow-sm sm:rounded-2xl sm:my-4 border transition-colors {card_cls}').style(f'--reader-font: {self.prose_font_css()}; --reader-lh: {self.line_height};')
                    self.scroll_area.on_scroll(self.handle_scroll)
                    with self.scroll_area:
                        for i, slide in enumerate(slides):
                            anchor = f'prose-anchor-{i + 1}'
                            txts = [s.text for s in slide.shapes if hasattr(s, "text") and s.text.strip()]
                            slide_title = txts[0].strip()[:56] if txts else f'Slide {i + 1}'
                            self.prose_toc_items.append({'label': f'Slide {i + 1}: {slide_title}', 'page': i + 1, 'anchor_id': anchor})
                            with ui.card().props(f'id={anchor}').classes('w-full mb-4 sm:mb-6 p-4 sm:p-6 rounded-xl sm:rounded-2xl shadow-sm border border-inherit bg-inherit'):
                                ui.label(f"Slide {i+1}").classes('text-xs font-bold text-indigo-500 uppercase mb-2')
                                if txts:
                                    ui.label(txts[0]).classes('text-base sm:text-lg font-bold mb-2 sm:mb-3 break-words')
                                    for t in txts[1:]: ui.markdown(f"• {t}").classes('ml-2 sm:ml-4 text-xs sm:text-sm break-words opacity-90')

                    if self.current_page > 1 and self.total_pages > 1:
                        target_pct = (self.current_page - 1) / (self.total_pages - 1)
                        ui.timer(0.4, lambda: self.scroll_area.scroll_to(percent=target_pct), once=True)
                except Exception as e:
                    ui.notify(f"Error reading PPTX: {e}", type='negative')

            elif self.file_type == 'text':
                try:
                    file_path = self.book_path / self.file_name
                    def _read_txt(fp):
                        with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                            return f.read()
                    content_txt = await asyncio.to_thread(_read_txt, file_path)
                    lines = content_txt.splitlines()
                    total_lines = max(1, len(lines))
                    self.prose_toc_items = []
                    for line_idx, raw_line in enumerate(lines):
                        stripped = raw_line.strip()
                        if stripped.startswith('#'):
                            heading_text = stripped.lstrip('#').strip()
                            if heading_text:
                                est_page = max(1, min(self.total_pages, round((line_idx / total_lines) * (self.total_pages - 1)) + 1))
                                self.prose_toc_items.append({'label': heading_text[:72], 'page': est_page, 'anchor_id': None})
                    self.scroll_area = ui.scroll_area().props('id=prose-card-container').classes(f'w-full flex-1 p-4 sm:p-8 border transition-colors {card_cls}').style(f'font-size: {self.font_size}px; --reader-font: {self.prose_font_css()}; --reader-lh: {self.line_height};')
                    self.scroll_area.on_scroll(self.handle_scroll)
                    with self.scroll_area:
                        ui.markdown(content_txt).classes('prose max-w-none lg:prose-xl mx-auto font-serif py-2 sm:p-8 break-words text-inherit')

                    if self.current_page > 1 and self.total_pages > 1:
                        target_pct = (self.current_page - 1) / (self.total_pages - 1)
                        ui.timer(0.4, lambda: self.scroll_area.scroll_to(percent=target_pct), once=True)
                except Exception as e:
                    ui.notify(f"Error reading text: {e}", type='negative')

            if found and self.file_type in ('docx', 'pptx', 'text'):
                self._build_prose_bottom_nav()

        if found and self.scroll_area and self.current_page == 1:
            await self.record_native_view(1)

    def _build_prose_milestones(self) -> list[Dict[str, Any]]:
        """Fallback sections when a native prose document has no headings."""
        items: list[Dict[str, Any]] = [{'label': 'Start of Document', 'page': 1, 'anchor_id': None}]
        if self.total_pages > 1:
            step = max(1, (self.total_pages + 9) // 10)
            for p in range(step + 1, self.total_pages, step):
                items.append({'label': f'Page {p}', 'page': p, 'anchor_id': None})
            items.append({'label': 'End of Document', 'page': self.total_pages, 'anchor_id': None})
        return items

    def _open_prose_toc_dialog(self) -> None:
        """Open a mobile-friendly Contents sheet for DOCX, PPTX, and TXT documents."""
        items = self.prose_toc_items or self._build_prose_milestones()
        with ui.dialog() as dlg, ui.card().classes(
            'w-[calc(100vw-2rem)] max-w-md max-h-[80vh] p-4 rounded-3xl bg-white border border-slate-200 shadow-2xl flex flex-col gap-3'
        ):
            with ui.row().classes('w-full items-center justify-between'):
                ui.label(f'Contents ({len(items)})').classes('text-sm font-bold text-slate-900')
                ui.button(icon='close', on_click=dlg.close).props('flat round dense color=grey-7 aria-label="Close Contents"').classes('min-w-[44px] min-h-[44px]')
            with ui.scroll_area().classes('w-full flex-1 min-h-[180px] max-h-[60vh]'):
                with ui.column().classes('w-full gap-1'):
                    for item in items:
                        async def _go(it=item):
                            dlg.close()
                            await self.jump_to_page(it['page'], anchor_id=it.get('anchor_id'))

                        with ui.button(on_click=_go).props('flat no-caps align=between').classes(
                            'w-full min-h-[44px] px-3 py-2 rounded-xl text-left text-xs font-semibold text-slate-800 hover:bg-indigo-50'
                        ):
                            with ui.row().classes('w-full items-center justify-between gap-2 flex-nowrap'):
                                ui.label(item['label']).classes('truncate flex-1 min-w-0 text-xs font-semibold text-slate-800')
                                ui.label(f"p. {item['page']}").classes('text-xs font-mono font-bold text-indigo-600 shrink-0')
        dlg.open()

    def _open_prose_jump_dialog(self) -> None:
        """Open a handheld-friendly Go-to-Page sheet for native prose formats."""
        with ui.dialog() as dlg, ui.card().classes(
            'w-[calc(100vw-2rem)] max-w-sm p-4 rounded-3xl bg-white border border-slate-200 shadow-2xl flex flex-col gap-3'
        ):
            with ui.row().classes('w-full items-center justify-between'):
                ui.label(f'Go to Page (1–{self.total_pages})').classes('text-sm font-bold text-slate-900')
                ui.button(icon='close', on_click=dlg.close).props('flat round dense color=grey-7 aria-label="Close Go to Page"').classes('min-w-[44px] min-h-[44px]')

            num_input = ui.input(
                value='',
                placeholder=f'Current: page {self.current_page}',
            ).props('outlined dense inputmode="numeric" enterkeyhint="go" clearable aria-label="Enter page number"').classes('w-full text-base')

            async def _submit():
                digits = ''.join(ch for ch in str(num_input.value or '') if ch.isdigit())
                dlg.close()
                if digits:
                    await self.jump_to_page(int(digits))

            num_input.on('keydown.enter', _submit)
            ui.button('Go to Page', on_click=_submit).props('unelevated color=indigo no-caps').classes('w-full min-h-[44px] rounded-xl text-sm font-bold')

            with ui.row().classes('w-full grid grid-cols-4 gap-1.5'):
                async def _quick(p: int):
                    dlg.close()
                    await self.jump_to_page(p)

                ui.button('⏮ Start', on_click=lambda: _quick(1)).props('outline dense no-caps color=indigo').classes('min-h-[44px] rounded-xl text-xs font-bold')
                ui.button('-10', on_click=lambda: _quick(max(1, self.current_page - 10))).props('outline dense no-caps color=indigo').classes('min-h-[44px] rounded-xl text-xs font-bold')
                ui.button('+10', on_click=lambda: _quick(min(self.total_pages, self.current_page + 10))).props('outline dense no-caps color=indigo').classes('min-h-[44px] rounded-xl text-xs font-bold')
                ui.button('End ⏭', on_click=lambda: _quick(self.total_pages)).props('outline dense no-caps color=indigo').classes('min-h-[44px] rounded-xl text-xs font-bold')

            if self.prose_jump_back_page is not None:
                back_p = self.prose_jump_back_page

                async def _go_back():
                    self.prose_jump_back_page = None
                    if self.prose_return_btn is not None:
                        self.prose_return_btn.set_visibility(False)
                    dlg.close()
                    await self.jump_to_page(back_p, record_history=False)

                ui.button(f'↩ Return to p. {back_p}', on_click=_go_back).props('flat no-caps color=indigo').classes(
                    'w-full min-h-[44px] rounded-xl text-xs font-bold border border-dashed border-indigo-400 bg-indigo-50'
                )
        dlg.open()

    def _build_prose_bottom_nav(self) -> None:
        """Render the unified bottom scrubber & jump dock for DOCX, PPTX, and TXT."""
        pct_val = round((self.current_page / max(self.total_pages, 1)) * 100.0)
        with ui.column().props('id=prose-bottom-nav').classes(
            'w-full bg-white/95 backdrop-blur-md border-t border-slate-200 px-3 pt-1.5 '
            'pb-[max(0.5rem,env(safe-area-inset-bottom,0.5rem))] gap-1 shrink-0 z-40 transition-transform duration-200'
        ):
            async def _return_from_pill():
                if self.prose_jump_back_page is None:
                    return
                target = self.prose_jump_back_page
                self.prose_jump_back_page = None
                if self.prose_return_btn is not None:
                    self.prose_return_btn.set_visibility(False)
                await self.jump_to_page(target, record_history=False)

            self.prose_return_btn = ui.button('', on_click=_return_from_pill).props('unelevated dense no-caps color=dark').classes(
                'mx-auto rounded-full px-3 min-h-[36px] text-xs font-bold'
            )
            self.prose_return_btn.set_visibility(False)

            with ui.row().classes('w-full max-w-2xl mx-auto items-center justify-between gap-2 flex-nowrap'):
                ui.button(icon='chevron_left', on_click=lambda: self.step_page(-1)) \
                    .props('outline dense color=grey-8 aria-label="Previous page"') \
                    .classes('min-w-[44px] min-h-[44px] rounded-xl shrink-0')

                with ui.button(on_click=self._open_prose_jump_dialog) \
                    .props('outline no-caps color=indigo aria-label="Jump to page"') \
                    .classes('flex-1 max-w-[260px] min-h-[44px] rounded-full px-3'):
                    self.hud_label = ui.label(f'Page {self.current_page} of {self.total_pages} ({pct_val}%)') \
                        .props('id=reader-hud-text').classes('text-xs font-bold font-mono truncate')

                ui.button(icon='chevron_right', on_click=lambda: self.step_page(1)) \
                    .props('outline dense color=grey-8 aria-label="Next page"') \
                    .classes('min-w-[44px] min-h-[44px] rounded-xl shrink-0')

            async def _on_slider_change(e):
                if self._syncing_slider:
                    return
                val = int(e.args if isinstance(e.args, (int, float)) else (self.prose_slider.value or 1))
                await self.jump_to_page(val)

            self.prose_slider = ui.slider(
                min=1,
                max=max(1, self.total_pages),
                value=self.current_page,
            ).props('color=indigo label aria-label="Reading progress scrubber"').classes('w-full max-w-2xl mx-auto px-1')
            self.prose_slider.on('change', _on_slider_change)


async def reader_page(
    book_id: str,
    page: Optional[int] = None,
    cfi: Optional[str] = None,
    highlight: Optional[str] = None,
):
    app.storage.client['page_path'] = '/read'
    from core.database.mongo_manager import mongo_db

    user_id = app.storage.user.get('user_id') or app.storage.user.get('token') or 'guest'
    from core.auth.jwt_handler import get_current_user_role
    user_role = get_current_user_role()
    book_doc = await mongo_db.get_book_details(book_id)
    canonical_id = (book_doc.get('id') or book_doc.get('book_id') if book_doc else None) or book_id
    total_pages = await mongo_db.get_or_resolve_page_count(canonical_id, book_doc)
    total_pages = max(1, total_pages)

    cur_p = 1
    saved_cfi = None
    existing_prog = None
    pref_theme = "light"
    pref_font_size = 16
    pref_font_family = "serif"
    pref_line_height = 1.65

    if user_id:
        user_prefs = await mongo_db.get_reader_preferences(user_id)
        if user_prefs:
            pref_theme = user_prefs.get('theme', pref_theme)
            pref_font_size = user_prefs.get('font_size', pref_font_size)
            pref_font_family = user_prefs.get('font_family', pref_font_family)
            pref_line_height = user_prefs.get('line_height', pref_line_height)

        existing_prog = await mongo_db.progress.get_reading_progress(user_id, canonical_id)
        if not existing_prog and canonical_id != book_id:
            existing_prog = await mongo_db.progress.get_reading_progress(user_id, book_id)
        if existing_prog:
            if existing_prog.get('current_page'):
                cur_p = int(existing_prog['current_page'])
            if existing_prog.get('cfi'):
                saved_cfi = str(existing_prog['cfi'])
            if existing_prog.get('theme'):
                pref_theme = existing_prog['theme']
            if existing_prog.get('font_size'):
                pref_font_size = existing_prog['font_size']
            if existing_prog.get('font_family'):
                pref_font_family = existing_prog['font_family']
            if existing_prog.get('line_height'):
                pref_line_height = existing_prog['line_height']

    is_deep_linked = False
    if page is not None and int(page) >= 1:
        cur_p = int(page)
        is_deep_linked = True
    if cfi:
        saved_cfi = str(cfi)
        is_deep_linked = True
    if highlight:
        is_deep_linked = True

    cur_p = max(1, min(cur_p, total_pages))

    reader = BookReader(
        book_id=canonical_id,
        current_page=cur_p,
        total_pages=total_pages,
        user_id=user_id,
        user_role=user_role,
        saved_cfi=saved_cfi,
        theme=pref_theme,
        font_size=pref_font_size,
        font_family=pref_font_family,
        line_height=pref_line_height,
        highlight=highlight,
        is_deep_linked=is_deep_linked,
        book_doc=book_doc,
    )
    await reader.build_ui()

    # Only initialize persistent reading entry if not arriving via a citation link
    if not existing_prog and not is_deep_linked:
        await reader.save_progress(cur_p)
