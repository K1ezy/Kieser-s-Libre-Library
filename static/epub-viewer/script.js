/**
 * Libre EPUB Reader - Core Lifecycle & Navigation Coordinator
 * Orchestrates ePub.js rendering, telemetry, progress syncing, and user input.
 */
(function() {
    'use strict';

    // 1. Initialization Parameters
    const urlParams = new URLSearchParams(window.location.search);
    const bookUrl = urlParams.get('file');
    const bookId = urlParams.get('book_id') || '';
    const initialCfi = urlParams.get('cfi') ? decodeURIComponent(urlParams.get('cfi')) : null;
    const initialPage = parseInt(urlParams.get('page') || '1', 10);
    const totalPages = Math.max(1, parseInt(urlParams.get('total') || '100', 10));

    const errorDiv = document.getElementById('error-msg');
    const pageInfo = document.getElementById('page-info');
    const toastDiv = document.getElementById('reader-toast');
    let toastTimer = null;

    if (!bookUrl) {
        if (errorDiv) {
            errorDiv.style.display = 'block';
            errorDiv.innerText = "Error: No book file specified in query parameters.";
        }
        return;
    }

    let book = null;
    let rendition = null;
    let lastNotifiedCfi = initialCfi || null;
    let lastNotifiedPage = initialPage;
    let saveDebounceTimer = null;
    let pendingSavePayload = null;
    const pendingViewedPages = new Set();
    const viewedThisSession = new Set();

    // 2. Global Reader Utilities
    function showToast(msg) {
        if (!toastDiv) return;
        toastDiv.innerText = msg;
        toastDiv.classList.add('show');
        if (toastTimer) clearTimeout(toastTimer);
        toastTimer = setTimeout(() => toastDiv.classList.remove('show'), 2400);
    }

    function dismissAllPopovers() {
        const ids = ['selection-popover', 'pop-note-container', 'highlight-popover', 'ai-explainer-card'];
        ids.forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = 'none';
        });
    }

    // 3. Progress Synchronization & Telemetry
    const ProgressSync = {
        updateHud(page, total, pct, cfi) {
            if (pageInfo) pageInfo.innerText = `Page ${page} of ${total} (${pct}%)`;
            try {
                window.parent.postMessage({
                    type: 'LIBRE_READER_PROGRESS',
                    book_id: bookId,
                    current_page: page,
                    total_pages: total,
                    percentage: pct,
                    cfi: cfi,
                    theme: window.ThemeManager.currentTheme,
                    font_size: window.ThemeManager.currentFontSize,
                    font_family: window.ThemeManager.currentFontFamily,
                    line_height: window.ThemeManager.currentLineHeight
                }, '*');
            } catch (err) {}
        },

        scheduleSave(payload, viewedPage = null) {
            if (viewedPage !== null && !viewedThisSession.has(viewedPage)) {
                viewedThisSession.add(viewedPage);
                pendingViewedPages.add(viewedPage);
            }
            pendingSavePayload = {
                ...payload,
                theme: window.ThemeManager.currentTheme,
                font_size: window.ThemeManager.currentFontSize,
                font_family: window.ThemeManager.currentFontFamily,
                line_height: window.ThemeManager.currentLineHeight
            };
            if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
            saveDebounceTimer = setTimeout(() => this.persistReadingProgress(pendingSavePayload), 500);
        },

        async persistReadingProgress(payload) {
            if (!payload || !payload.book_id) return;
            const viewedPages = [...pendingViewedPages].slice(0, 128);
            try {
                const response = await fetch('/api/progress/sync', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ...payload, viewed_pages: viewedPages })
                });
                if (!response.ok || (await response.json()).status !== 'ok') throw new Error('Progress sync failed');
                viewedPages.forEach(page => pendingViewedPages.delete(page));
                if (pendingSavePayload === payload) {
                    if (pendingViewedPages.size) this.scheduleSave(payload);
                    else pendingSavePayload = null;
                }
            } catch (err) {
                console.error("[EPUB Progress] Persist error:", err);
            }
        },

        flushPendingSave() {
            if (!pendingSavePayload) return;
            if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
            const pages = [...pendingViewedPages];
            for (let i = 0; i < Math.max(1, pages.length); i += 128) {
                const data = JSON.stringify({ ...pendingSavePayload, viewed_pages: pages.slice(i, i + 128) });
                if (navigator.sendBeacon) {
                    navigator.sendBeacon('/api/progress/sync', new Blob([data], { type: 'application/json' }));
                } else {
                    fetch('/api/progress/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: data, keepalive: true });
                }
            }
            pendingSavePayload = null;
        }
    };

    window.addEventListener('beforeunload', () => ProgressSync.flushPendingSave());
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') ProgressSync.flushPendingSave();
    });

    // 4. Keyboard Shortcuts & Parent Navigation
    function handleKeyDown(e) {
        if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
        if (e.key === "ArrowLeft" || e.key === "PageUp" || e.key === "j") {
            if (rendition) rendition.prev();
            e.preventDefault();
        } else if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === "k") {
            if (rendition) rendition.next();
            e.preventDefault();
        } else if (e.key === "t" || e.key === "T") {
            window.ThemeManager.cycleTheme();
            e.preventDefault();
        } else if (e.key === "h" || e.key === "H") {
            window.AnnotationManager.toggleDrawer();
            e.preventDefault();
        } else if (e.key === "+" || e.key === "=") {
            window.ThemeManager.applyFontSize(window.ThemeManager.currentFontSize + 1, true);
            e.preventDefault();
        } else if (e.key === "-" || e.key === "_") {
            window.ThemeManager.applyFontSize(window.ThemeManager.currentFontSize - 1, true);
            e.preventDefault();
        } else if (e.key === "Escape") {
            dismissAllPopovers();
            const pop = document.getElementById('appearance-popover');
            const drawer = document.getElementById('annotations-drawer');
            if (pop) pop.style.display = 'none';
            if (drawer) drawer.classList.remove('open');
        }
    }

    function focusEpubSurface() {
        const area = document.getElementById('viewer') || document.body;
        if (area && !area.hasAttribute('tabindex')) area.setAttribute('tabindex', '-1');
        try {
            window.focus();
            if (area) area.focus({ preventScroll: true });
        } catch (_) {}
    }

    document.addEventListener('pointerdown', (e) => {
        if (e.target && (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON', 'A'].includes(e.target.tagName) || e.target.isContentEditable)) return;
        focusEpubSurface();
    });

    document.addEventListener('mouseup', (e) => {
        if (!rendition) return;
        if (e.button === 3) { rendition.prev(); e.preventDefault(); }
        else if (e.button === 4) { rendition.next(); e.preventDefault(); }
    });

    document.addEventListener("keydown", handleKeyDown);

    window.addEventListener('message', (e) => {
        if (!e.data) return;
        if (e.data.type === 'READER_FOCUS') {
            focusEpubSurface();
            return;
        }
        if (!rendition) return;
        if (e.data.type === 'READER_NAVIGATE') {
            if (e.data.action === 'next') rendition.next();
            else if (e.data.action === 'prev') rendition.prev();
        } else if (e.data.type === 'SET_THEME' && e.data.theme) {
            window.ThemeManager.applyTheme(e.data.theme, true);
        }
    });

    document.addEventListener('click', (e) => {
        const popovers = ['selection-popover', 'highlight-popover', 'ai-explainer-card'];
        popovers.forEach(id => {
            const el = document.getElementById(id);
            if (el && !el.contains(e.target) && e.target !== el) el.style.display = 'none';
        });
    });

    // Touch gestures inside each rendered chapter: horizontal swipe or edge-tap turns the
    // page; a center-tap asks the parent window to toggle immersive chrome. Text selection
    // and taps that are really scrolls are left untouched.
    function bindReaderGestures(doc, win) {
        if (!doc || doc._libreGestures) return;
        doc._libreGestures = true;
        let sx = 0, sy = 0, st = 0;
        doc.addEventListener('touchstart', (e) => {
            if (!e.touches || e.touches.length !== 1) { st = 0; return; }
            const t = e.touches[0];
            sx = t.clientX; sy = t.clientY; st = Date.now();
        }, { passive: true });
        doc.addEventListener('touchend', (e) => {
            if (!st) return;
            const t = e.changedTouches[0];
            const dx = t.clientX - sx, dy = t.clientY - sy, dt = Date.now() - st;
            st = 0;
            try {
                const sel = win.getSelection && win.getSelection();
                if (sel && String(sel).trim()) return;
            } catch (err) {}
            // Horizontal swipe (dominant over vertical) turns the page.
            if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.4) {
                if (dx < 0) { rendition.next(); } else { rendition.prev(); }
                return;
            }
            // Tap (minimal movement): edges turn pages, center toggles chrome.
            if (dt < 300 && Math.abs(dx) < 12 && Math.abs(dy) < 12) {
                const w = win.innerWidth || doc.documentElement.clientWidth || 360;
                if (t.clientX < w * 0.28) { rendition.prev(); }
                else if (t.clientX > w * 0.72) { rendition.next(); }
                else { try { window.parent.postMessage({ type: 'READER_TOGGLE_CHROME' }, '*'); } catch (err) {} }
            }
        }, { passive: true });
    }

    // 5. Initialize Sub-Modules
    window.ThemeManager.init();

    window.AnnotationManager.init({
        bookId,
        getRendition: () => rendition,
        getPageNum: () => lastNotifiedPage,
        showToast,
        dismissAllPopovers
    });

    window.TarsExplainer.init({
        bookId,
        showToast,
        dismissAllPopovers
    });

    // 6. Launch ePub.js Engine
    try {
        book = ePub(bookUrl);
        rendition = book.renderTo("viewer", {
            width: "100%",
            height: "100%",
            flow: "paginated",
            manager: "default"
        });

        window.ThemeManager.setRendition(rendition);

        if (initialCfi) {
            rendition.display(initialCfi).catch(() => rendition.display());
        } else if (initialPage <= 1) {
            rendition.display();
        }

        window.AnnotationManager.fetchAnnotations();

        // Passage Selection Listener
        rendition.on('selected', (cfiRange, contents) => {
            window.AnnotationManager.activeCfiRange = cfiRange;
            try {
                const iframe = document.querySelector('#viewer iframe');
                const iframeRect = iframe ? iframe.getBoundingClientRect() : { left: 0, top: 0 };
                const sel = contents.window.getSelection();
                window.AnnotationManager.activeSelectedText = sel ? sel.toString().trim() : '';
                if (!window.AnnotationManager.activeSelectedText) return;

                const rangeRect = (sel && sel.rangeCount > 0) ? sel.getRangeAt(0).getBoundingClientRect() : null;
                const popWidth = 240;
                const x = Math.max(12, Math.min(window.innerWidth - popWidth - 12, iframeRect.left + (rangeRect ? rangeRect.left + rangeRect.width / 2 - popWidth / 2 : 100)));
                const y = Math.max(60, iframeRect.top + (rangeRect ? rangeRect.top - 48 : 100));

                dismissAllPopovers();
                const selPop = document.getElementById('selection-popover');
                const noteBox = document.getElementById('pop-note-container');
                const noteInput = document.getElementById('pop-note-text');
                if (selPop) {
                    selPop.style.left = `${x}px`;
                    selPop.style.top = `${y}px`;
                    selPop.style.display = 'flex';
                    if (noteBox) noteBox.style.display = 'none';
                    if (noteInput) noteInput.value = '';
                }
            } catch (err) {}
        });

        // Instant Spine / Lazy CFI Restoration (Non-blocking)
        book.ready.then(() => {
            const spineLen = (book.spine && book.spine.length) || (book.spine && book.spine.spineItems && book.spine.spineItems.length) || (book.spine && book.spine.items && book.spine.items.length) || 0;
            if (!initialCfi && initialPage > 1 && totalPages > 1 && spineLen > 0) {
                const fraction = Math.max(0, Math.min(1, (initialPage - 1) / (totalPages - 1)));
                const spineIdx = Math.min(spineLen - 1, Math.floor(fraction * spineLen));
                const item = book.spine.get ? book.spine.get(spineIdx) : (book.spine.spineItems ? book.spine.spineItems[spineIdx] : null);
                if (item && item.href) {
                    rendition.display(item.href).catch(() => rendition.display());
                } else {
                    rendition.display();
                }
            } else if (!initialCfi && initialPage > 1) {
                rendition.display();
            }

            // Generate precise CFI locations asynchronously during idle time without blocking UI
            const generateLocationsAsync = () => {
                if (book && book.locations) {
                    book.locations.generate(1600).catch(() => {});
                }
            };
            if ('requestIdleCallback' in window) {
                window.requestIdleCallback(generateLocationsAsync, { timeout: 3000 });
            } else {
                setTimeout(generateLocationsAsync, 1000);
            }
        }).catch(() => {});

        // Relocation & Progress Telemetry
        rendition.on('relocated', (location) => {
            if (!location || !location.start) return;
            const curCfi = location.start.cfi;

            let pct = 0;
            const spineLen = (book.spine && book.spine.length) || (book.spine && book.spine.spineItems && book.spine.spineItems.length) || (book.spine && book.spine.items && book.spine.items.length) || 0;
            if (book.locations && typeof book.locations.length === 'function' && book.locations.length() > 0) {
                pct = book.locations.percentageFromCfi(curCfi);
            } else if (spineLen > 0) {
                pct = (location.start.index || 0) / Math.max(1, spineLen);
            }
            if (isNaN(pct) || pct === null || pct === undefined) {
                pct = 0;
            } else {
                pct = Math.max(0, Math.min(1, pct));
            }

            const curPage = Math.max(1, Math.min(totalPages, Math.round(pct * (totalPages - 1)) + 1));
            const pctInt = Math.round(pct * 100);

            ProgressSync.updateHud(curPage, totalPages, pctInt, curCfi);

            if (curCfi === lastNotifiedCfi && curPage === lastNotifiedPage && viewedThisSession.has(curPage)) return;

            lastNotifiedCfi = curCfi;
            lastNotifiedPage = curPage;

            ProgressSync.scheduleSave({
                book_id: bookId,
                current_page: curPage,
                total_pages: totalPages,
                progress_percent: Math.round(pct * 1000) / 10,
                cfi: curCfi,
                status: (curPage >= totalPages && totalPages > 1) ? 'completed' : 'reading',
                client_timestamp: Date.now() / 1000
            }, curPage);
        });

        const nextBtn = document.getElementById('next');
        const prevBtn = document.getElementById('prev');
        if (nextBtn) nextBtn.addEventListener("click", () => rendition.next());
        if (prevBtn) prevBtn.addEventListener("click", () => rendition.prev());

        rendition.hooks.content.register((contents) => {
            contents.document.addEventListener("keydown", handleKeyDown);
            contents.document.addEventListener("pointerdown", () => {
                try { contents.window.focus(); } catch (_) {}
            });
            contents.document.addEventListener("mouseup", (ev) => {
                if (ev.button === 3) { rendition.prev(); ev.preventDefault(); }
                else if (ev.button === 4) { rendition.next(); ev.preventDefault(); }
            });
            contents.document.addEventListener("click", () => dismissAllPopovers());
            bindReaderGestures(contents.document, contents.window);
        });

    } catch (e) {
        console.error("[EPUB Engine] Error:", e);
        if (errorDiv) {
            errorDiv.style.display = 'block';
            errorDiv.innerText = "Fatal Reader Error: " + e.message;
        }
    }
})();
