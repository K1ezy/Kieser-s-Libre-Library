/**
 * Libre PDF Reader - Core Lifecycle & Virtualized Rendering Engine
 * Handles PDF.js worker setup, lazy page rendering via IntersectionObserver,
 * selectable text layers with normalized highlight bounding boxes, and zoom controls.
 */
(function() {
    'use strict';

    if (typeof pdfjsLib !== 'undefined') {
        pdfjsLib.GlobalWorkerOptions.workerSrc = '/static/vendor/pdfjs/pdf.worker.min.js';
    }

    // 1. Initialization Parameters
    const urlParams = new URLSearchParams(window.location.search);
    const fileUrl = urlParams.get('file');
    const bookId = urlParams.get('book_id') || '';
    const initialPage = Math.max(1, parseInt(urlParams.get('page') || '1', 10));
    const paramTotal = parseInt(urlParams.get('total') || '0', 10);
    const highlightQuery = (urlParams.get('highlight') || '').trim();
    let hasScrolledToHighlight = false;

    const viewerContainer = document.getElementById('viewer-container');
    const pdfViewer = document.getElementById('pdf-viewer');
    const errorDiv = document.getElementById('error-msg');
    const pageInfo = document.getElementById('page-info');
    const pageNumInput = document.getElementById('page-num-input');
    const pageCountDisplay = document.getElementById('page-count-display');
    const loaderDiv = document.getElementById('initial-loader');
    const toastDiv = document.getElementById('reader-toast');
    let toastTimer = null;

    if (!fileUrl) {
        if (loaderDiv) loaderDiv.style.display = 'none';
        if (errorDiv) {
            errorDiv.style.display = 'block';
            errorDiv.innerText = "Error: No PDF document specified in query parameters.";
        }
        return;
    }

    let pdfDoc = null;
    let totalPages = paramTotal > 0 ? paramTotal : 1;
    let currentPage = initialPage;
    let lastNotifiedPage = initialPage;
    let currentScale = 1.25;
    let nativePageWidth = 595;
    let nativePageHeight = 842;
    const renderedPages = new Set();
    const visiblePages = new Set();
    const pageContainers = [];
    let saveDebounceTimer = null;
    let pendingSavePayload = null;
    const pendingViewedPages = new Set();
    const viewedThisSession = new Set();
    let restoringInitialPage = initialPage > 1;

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

    function applyCitationHighlight(container, query) {
        if (!query || !query.trim()) return;
        const normTokens = query.toLowerCase().replace(/[^a-z0-9\s]/g, ' ').split(/\s+/).filter(t => t.length > 2);
        if (normTokens.length === 0) return;

        const spans = container.querySelectorAll('span');
        let firstMatch = null;

        spans.forEach(span => {
            const spanText = (span.textContent || '').toLowerCase();
            const matched = normTokens.some(tok => spanText.includes(tok));
            if (matched) {
                span.classList.add('citation-pulse');
                if (!firstMatch) firstMatch = span;
            }
        });

        if (firstMatch && !hasScrolledToHighlight) {
            hasScrolledToHighlight = true;
            setTimeout(() => {
                firstMatch.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }, 350);
        }
    }

    // 3. Progress Synchronization & Telemetry
    const ProgressSync = {
        calculatePercentage(page, total) {
            if (total <= 1) return 100.0;
            return Math.max(0.0, Math.min(100.0, Math.round(((page - 1) / (total - 1)) * 1000) / 10));
        },

        updateHud(page, total) {
            const pct = this.calculatePercentage(page, total);
            const pctInt = Math.round(pct);
            if (pageInfo) pageInfo.innerText = `Page ${page} of ${total} (${pctInt}%)`;
            if (pageNumInput) pageNumInput.value = page;
            if (pageCountDisplay) pageCountDisplay.innerText = `of ${total}`;
            if (window.LibreReaderNav) {
                window.LibreReaderNav.updateState({ page, total, pct: pctInt });
            }

            try {
                window.parent.postMessage({
                    type: 'LIBRE_READER_PROGRESS',
                    book_id: bookId,
                    current_page: page,
                    total_pages: total,
                    percentage: pctInt,
                    theme: window.ThemeManager.currentTheme
                }, '*');
            } catch(e) {}
        },

        scheduleSave(payload, viewedPage = null) {
            if (viewedPage !== null && !viewedThisSession.has(viewedPage)) {
                viewedThisSession.add(viewedPage);
                pendingViewedPages.add(viewedPage);
            }
            pendingSavePayload = {
                ...payload,
                theme: window.ThemeManager.currentTheme
            };
            if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
            saveDebounceTimer = setTimeout(() => this.persistProgress(pendingSavePayload), 500);
        },

        async persistProgress(payload) {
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
            } catch(e) {
                console.error("[PDF Progress] Persist error:", e);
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

    function recordVisiblePage(pageNum) {
        if (restoringInitialPage) return;
        currentPage = pageNum;
        ProgressSync.updateHud(pageNum, totalPages);
        if (pageNum !== lastNotifiedPage || !viewedThisSession.has(pageNum)) {
            lastNotifiedPage = pageNum;
            ProgressSync.scheduleSave({
                book_id: bookId,
                current_page: pageNum,
                total_pages: totalPages,
                progress_percent: ProgressSync.calculatePercentage(pageNum, totalPages),
                status: (pageNum >= totalPages && totalPages > 1) ? 'completed' : 'reading',
                client_timestamp: Date.now() / 1000
            }, pageNum);
        }
    }

    // 4. Zoom & Viewport Scaling
    function setScale(newScale) {
        currentScale = Math.max(0.6, Math.min(3.5, newScale));
        renderedPages.clear();

        if (nativePageWidth && nativePageHeight) {
            const newW = Math.floor(nativePageWidth * currentScale);
            const newH = Math.floor(nativePageHeight * currentScale);
            pageContainers.forEach(container => {
                container.style.width = `${newW}px`;
                container.style.height = `${newH}px`;
                container.style.minHeight = `${newH}px`;
            });
        }

        const viewerRect = viewerContainer ? viewerContainer.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };

        pageContainers.forEach(container => {
            const pageNum = parseInt(container.getAttribute('data-page-number'), 10);
            const rect = container.getBoundingClientRect();
            const isVisible = (rect.bottom >= viewerRect.top - 250 && rect.top <= viewerRect.bottom + 250);

            if (isVisible) {
                renderPage(pageNum, container);
            } else {
                const canvas = container.querySelector('.pdf-canvas');
                if (canvas && canvas._renderTask) {
                    try { canvas._renderTask.cancel(); } catch(e) {}
                    canvas._renderTask = null;
                }
            }
        });
    }

    function zoomIn() { setScale(currentScale + 0.25); }
    function zoomOut() { setScale(currentScale - 0.25); }
    function zoomReset() {
        if (!viewerContainer) return;
        const pad = (viewerContainer.clientWidth < 640) ? 16 : 48;
        const availWidth = Math.max(280, viewerContainer.clientWidth - pad);
        const targetScale = availWidth / (nativePageWidth || 600);
        setScale(Math.max(0.6, Math.min(3.0, targetScale)));
    }

    // 5. Page Navigation (with programmatic scroll lock so IntersectionObserver never reverts HUD)
    let programmaticTargetPage = null;
    let programmaticScrollUntil = 0;
    let pendingResizeJump = null;
    let pdfResizeTimer = null;

    window.addEventListener('resize', () => {
        if (!pendingResizeJump || Date.now() >= pendingResizeJump.expiresAt) return;
        const targetPage = pendingResizeJump.page;
        if (pdfResizeTimer) clearTimeout(pdfResizeTimer);
        pdfResizeTimer = setTimeout(() => {
            if (!pendingResizeJump || Date.now() > pendingResizeJump.expiresAt) {
                pendingResizeJump = null;
                return;
            }
            const targetEl = pageContainers[targetPage - 1];
            if (targetEl && viewerContainer) {
                viewerContainer.scrollTo({ top: Math.max(0, targetEl.offsetTop - 16), behavior: 'instant' });
            }
        }, 140);
    });

    function scrollToPage(pageNum, opts) {
        pageNum = Math.max(1, Math.min(totalPages, pageNum));
        const target = pageContainers[pageNum - 1];
        if (target) {
            pendingResizeJump = { page: pageNum, expiresAt: Date.now() + 1400 };
            const distance = Math.abs(pageNum - currentPage);
            const useInstant = Boolean((opts && opts.instant) || distance > 3);
            if (useInstant) {
                // Cancel stale off-screen render tasks so long mobile jumps stay snappy
                pageContainers.forEach((container) => {
                    const p = parseInt(container.getAttribute('data-page-number'), 10);
                    if (Math.abs(p - pageNum) > 2) {
                        const canvas = container.querySelector('.pdf-canvas');
                        if (canvas && canvas._renderTask) {
                            try { canvas._renderTask.cancel(); } catch (_) {}
                            canvas._renderTask = null;
                        }
                    }
                });
            }
            programmaticTargetPage = pageNum;
            programmaticScrollUntil = Date.now() + (useInstant ? 350 : 700);
            currentPage = pageNum;
            if (!renderedPages.has(pageNum)) {
                renderPage(pageNum, target);
            }
            if (useInstant) {
                if (pageNum > 1 && !renderedPages.has(pageNum - 1) && pageContainers[pageNum - 2]) {
                    renderPage(pageNum - 1, pageContainers[pageNum - 2]);
                }
                if (pageNum < totalPages && !renderedPages.has(pageNum + 1) && pageContainers[pageNum]) {
                    renderPage(pageNum + 1, pageContainers[pageNum]);
                }
            }
            if (viewerContainer) {
                const top = Math.max(0, target.offsetTop - 16);
                viewerContainer.scrollTo({ top, behavior: useInstant ? 'instant' : 'smooth' });
            } else {
                target.scrollIntoView({ behavior: useInstant ? 'instant' : 'smooth', block: 'start' });
            }
            ProgressSync.updateHud(pageNum, totalPages);
            lastNotifiedPage = pageNum;
            ProgressSync.scheduleSave({
                book_id: bookId,
                current_page: pageNum,
                total_pages: totalPages,
                progress_percent: ProgressSync.calculatePercentage(pageNum, totalPages),
                status: (pageNum >= totalPages && totalPages > 1) ? 'completed' : 'reading',
                client_timestamp: Date.now() / 1000
            }, pageNum);
        }
    }

    function nextPage() { scrollToPage(currentPage + 1); }
    function prevPage() { scrollToPage(currentPage - 1); }

    // 6. Virtualized Page Rendering Pipeline
    function createPageSkeleton(pageNum, estWidth, estHeight) {
        const container = document.createElement('div');
        container.className = 'page-container';
        container.setAttribute('data-page-number', pageNum);
        container.id = `pdf-page-${pageNum}`;
        if (estWidth && estHeight) {
            container.style.width = `${estWidth}px`;
            container.style.height = `${estHeight}px`;
            container.style.minHeight = `${estHeight}px`;
        }

        const canvas = document.createElement('canvas');
        canvas.className = 'pdf-canvas';

        const textLayer = document.createElement('div');
        textLayer.className = 'textLayer';

        const annLayer = document.createElement('div');
        annLayer.className = 'page-annotations-layer';

        container.appendChild(canvas);
        container.appendChild(textLayer);
        container.appendChild(annLayer);
        pageContainers.push(container);

        bindTextSelectionOnContainer(container, pageNum);
        return container;
    }

    async function renderPage(pageNum, container) {
        if (!pdfDoc) return;
        const canvas = container.querySelector('.pdf-canvas');
        const textLayer = container.querySelector('.textLayer');
        if (!canvas) return;

        // Cancel previous active render task on this canvas if any
        if (canvas._renderTask) {
            try { canvas._renderTask.cancel(); } catch(e) {}
            canvas._renderTask = null;
        }

        try {
            const page = await pdfDoc.getPage(pageNum);
            const viewport = page.getViewport({ scale: currentScale });

            // High-DPI / Retina Crisp Rendering:
            // Query device pixel ratio, capped between 1.75 and 3.0 to prevent memory exhaustion
            // while guaranteeing razor-sharp vector typography on high-density phone and desktop screens.
            const dpr = window.devicePixelRatio || 1;
            const outputScale = Math.min(Math.max(dpr, 1.75), 3.0);

            const cssWidth = Math.floor(viewport.width);
            const cssHeight = Math.floor(viewport.height);

            // CSS layout dimensions (logical units)
            canvas.style.width = `${cssWidth}px`;
            canvas.style.height = `${cssHeight}px`;
            container.style.width = `${cssWidth}px`;
            container.style.height = `${cssHeight}px`;

            // Backing store buffer (high-resolution physical pixels)
            canvas.width = Math.floor(viewport.width * outputScale);
            canvas.height = Math.floor(viewport.height * outputScale);

            const ctx = canvas.getContext('2d');
            if (ctx) {
                ctx.imageSmoothingEnabled = true;
                ctx.imageSmoothingQuality = 'high';
            }

            // High-DPI affine transformation matrix for PDF.js
            const transform = outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : null;

            const renderTask = page.render({
                canvasContext: ctx,
                transform: transform,
                viewport: viewport
            });
            canvas._renderTask = renderTask;
            await renderTask.promise;
            canvas._renderTask = null;

            if (textLayer) {
                textLayer.innerHTML = '';
                textLayer.style.width = `${cssWidth}px`;
                textLayer.style.height = `${cssHeight}px`;

                const textContent = await page.getTextContent();
                await pdfjsLib.renderTextLayer({
                    textContent,
                    container: textLayer,
                    viewport,
                    textDivs: []
                }).promise;

                // TARS AI Citation Deep-Link Passage Highlighting
                if (highlightQuery && (pageNum === initialPage || !initialPage)) {
                    applyCitationHighlight(textLayer, highlightQuery);
                }
            }

            renderedPages.add(pageNum);
            if (visiblePages.has(pageNum)) recordVisiblePage(pageNum);
            if (window.AnnotationManager) {
                window.AnnotationManager.renderHighlightsForPage(pageNum, container);
            }
        } catch(e) {
            if (e && e.name !== 'RenderingCancelledException') {
                console.error(`[PDF Render] Error page ${pageNum}:`, e);
            }
        }
    }

    function bindTextSelectionOnContainer(container, pageNum) {
        container.addEventListener('mouseup', () => {
            const sel = window.getSelection();
            if (!sel || sel.isCollapsed) return;

            const selectedText = sel.toString().trim();
            if (!selectedText) return;

            const range = sel.getRangeAt(0);
            const containerRect = container.getBoundingClientRect();
            const clientRects = range.getClientRects();
            if (!clientRects || clientRects.length === 0) return;

            const normRects = [];
            for (let i = 0; i < clientRects.length; i++) {
                const r = clientRects[i];
                if (r.width <= 1 || r.height <= 1) continue;
                normRects.push({
                    xNorm: Math.max(0, (r.left - containerRect.left) / containerRect.width),
                    yNorm: Math.max(0, (r.top - containerRect.top) / containerRect.height),
                    wNorm: Math.min(1, r.width / containerRect.width),
                    hNorm: Math.min(1, r.height / containerRect.height)
                });
            }

            if (normRects.length === 0) return;

            window.AnnotationManager.activeSelectionData = {
                text: selectedText,
                pageNumber: pageNum,
                rects: normRects
            };

            const lastR = clientRects[0];
            const popWidth = 240;
            const x = Math.max(12, Math.min(window.innerWidth - popWidth - 12, lastR.left + lastR.width / 2 - popWidth / 2));
            const y = Math.max(60, lastR.top - 48);

            dismissAllPopovers();
            const pop = document.getElementById('selection-popover');
            const noteBox = document.getElementById('pop-note-container');
            const noteText = document.getElementById('pop-note-text');
            if (pop) {
                pop.style.left = `${x}px`;
                pop.style.top = `${y}px`;
                pop.style.display = 'flex';
                if (noteBox) noteBox.style.display = 'none';
                if (noteText) noteText.value = '';
            }
        });
    }

    // 7. IntersectionObserver for Virtualized Rendering & HUD Tracking
    const observer = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            const pageNum = parseInt(entry.target.getAttribute('data-page-number'), 10);
            if (entry.intersectionRatio > 0.45) visiblePages.add(pageNum);
            else visiblePages.delete(pageNum);
            if (entry.isIntersecting) {
                if (!renderedPages.has(pageNum)) {
                    renderPage(pageNum, entry.target);
                }
                if (entry.intersectionRatio > 0.45 && renderedPages.has(pageNum)) {
                    if (programmaticTargetPage !== null && Date.now() < programmaticScrollUntil) {
                        if (pageNum === programmaticTargetPage) {
                            programmaticTargetPage = null;
                            programmaticScrollUntil = 0;
                            recordVisiblePage(pageNum);
                        }
                    } else {
                        programmaticTargetPage = null;
                        recordVisiblePage(pageNum);
                    }
                }
            }
        });
    }, { root: viewerContainer, threshold: [0.1, 0.5] });

    // 8. Keyboard Shortcuts & Global Click Listeners
    function handleKeyDown(e) {
        if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
        if (e.key === "ArrowLeft" || e.key === "PageUp" || e.key === "j") { prevPage(); e.preventDefault(); }
        else if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === "k") { nextPage(); e.preventDefault(); }
        else if (e.key === "+" || e.key === "=") { zoomIn(); e.preventDefault(); }
        else if (e.key === "-" || e.key === "_") { zoomOut(); e.preventDefault(); }
        else if (e.key === "t" || e.key === "T") { window.ThemeManager.cycleTheme(); e.preventDefault(); }
        else if (e.key === "h" || e.key === "H") { window.AnnotationManager.toggleDrawer(); e.preventDefault(); }
        else if (e.key === "Escape") {
            dismissAllPopovers();
            const pop = document.getElementById('appearance-popover');
            const drawer = document.getElementById('annotations-drawer');
            if (pop) pop.style.display = 'none';
            if (drawer) drawer.classList.remove('open');
        }
    }

    // Click-to-focus binding so clicking anywhere on a PDF page instantly enables Left/Right arrow keys
    function focusViewerSurface() {
        if (!viewerContainer) return;
        if (!viewerContainer.hasAttribute('tabindex')) viewerContainer.setAttribute('tabindex', '-1');
        try {
            window.focus();
            viewerContainer.focus({ preventScroll: true });
        } catch (_) {}
    }

    if (viewerContainer) {
        viewerContainer.setAttribute('tabindex', '-1');
        viewerContainer.style.outline = 'none';
        viewerContainer.addEventListener('pointerdown', (e) => {
            if (e.target && (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON', 'A'].includes(e.target.tagName) || e.target.isContentEditable)) return;
            focusViewerSurface();
        });
    }

    document.addEventListener('mouseup', (e) => {
        if (e.button === 3) { prevPage(); e.preventDefault(); }
        else if (e.button === 4) { nextPage(); e.preventDefault(); }
    });

    document.addEventListener("keydown", handleKeyDown);

    window.addEventListener('message', (e) => {
        if (!e.data) return;
        if (e.data.type === 'READER_NAVIGATE') {
            if (e.data.action === 'next') nextPage();
            else if (e.data.action === 'prev') prevPage();
            else if (e.data.action === 'first') {
                if (window.LibreReaderNav) window.LibreReaderNav.jumpTo(1);
                else scrollToPage(1, { instant: true });
            } else if (e.data.action === 'last') {
                if (window.LibreReaderNav) window.LibreReaderNav.jumpTo(totalPages);
                else scrollToPage(totalPages, { instant: true });
            } else if (e.data.action === 'goto' && e.data.page) {
                if (window.LibreReaderNav) window.LibreReaderNav.jumpTo(e.data.page);
                else scrollToPage(parseInt(e.data.page, 10) || 1);
            } else if (e.data.action === 'open_jump' && window.LibreReaderNav) {
                window.LibreReaderNav.openJumpPopover();
            } else if (e.data.action === 'toggle_toc' && window.LibreReaderNav) {
                window.LibreReaderNav.toggleTocDrawer();
            }
        } else if (e.data.type === 'READER_IMMERSIVE') {
            if (window.LibreReaderNav) window.LibreReaderNav.setImmersive(!!e.data.active);
        } else if (e.data.type === 'READER_FOCUS') {
            focusViewerSurface();
        } else if (e.data.type === 'SET_THEME' && e.data.theme) {
            window.ThemeManager.applyTheme(e.data.theme, true);
        }
    });

    // Touch zones: the document scrolls vertically, so a quick edge-tap (not a scroll) jumps a
    // page and a center-tap asks the parent window to toggle immersive chrome. Scrolls, long
    // presses, and text selection are ignored.
    (function bindPdfGestures() {
        const area = viewerContainer || document.body;
        if (!area || area._libreGestures) return;
        area._libreGestures = true;
        let sx = 0, sy = 0, st = 0;
        area.addEventListener('touchstart', (e) => {
            if (!e.touches || e.touches.length !== 1) { st = 0; return; }
            const t = e.touches[0];
            sx = t.clientX; sy = t.clientY; st = Date.now();
        }, { passive: true });
        area.addEventListener('touchend', (e) => {
            if (!st) return;
            const t = e.changedTouches[0];
            const dx = Math.abs(t.clientX - sx), dy = Math.abs(t.clientY - sy), dt = Date.now() - st;
            st = 0;
            if (dt >= 320 || dx >= 12 || dy >= 12) return; // it was a scroll / long-press
            const sel = window.getSelection();
            if (sel && String(sel).trim()) return;
            const w = window.innerWidth;
            if (t.clientX < w * 0.22) { prevPage(); }
            else if (t.clientX > w * 0.78) { nextPage(); }
            else { try { window.parent.postMessage({ type: 'READER_TOGGLE_CHROME' }, '*'); } catch (err) {} }
        }, { passive: true });
    })();

    document.addEventListener('click', (e) => {
        const popovers = ['selection-popover', 'highlight-popover', 'ai-explainer-card'];
        popovers.forEach(id => {
            const el = document.getElementById(id);
            if (el && !el.contains(e.target) && e.target !== el) el.style.display = 'none';
        });
    });

    // 9. Controls Button Binding
    const zoomInBtn = document.getElementById('zoom-in');
    const zoomOutBtn = document.getElementById('zoom-out');
    const zoomResetBtn = document.getElementById('zoom-reset');

    if (zoomInBtn) zoomInBtn.addEventListener('click', zoomIn);
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', zoomOut);
    if (zoomResetBtn) zoomResetBtn.addEventListener('click', zoomReset);

    if (window.LibreReaderNav) {
        window.LibreReaderNav.init({
            onJumpPage: (p) => scrollToPage(p),
            onJumpToc: (item) => {
                if (item && typeof item.page === 'number') scrollToPage(item.page, { instant: true });
            },
            onJumpBack: (prev) => {
                if (prev && prev.page) scrollToPage(prev.page, { instant: true });
            },
            onPrev: prevPage,
            onNext: nextPage,
            getCurrentState: () => ({ page: currentPage, total: totalPages }),
            showToast,
        });
    } else {
        const prevBtn = document.getElementById('prev');
        const nextBtn = document.getElementById('next');
        if (prevBtn) prevBtn.addEventListener('click', prevPage);
        if (nextBtn) nextBtn.addEventListener('click', nextPage);
    }

    async function loadPdfOutline(doc) {
        if (!window.LibreReaderNav) return;
        const items = [];
        try {
            const outline = await doc.getOutline();
            const walk = async (entries, level) => {
                if (!Array.isArray(entries)) return;
                for (const entry of entries) {
                    let pageNum = null;
                    try {
                        let dest = entry.dest;
                        if (typeof dest === 'string') dest = await doc.getDestination(dest);
                        if (Array.isArray(dest) && dest[0]) {
                            const idx = await doc.getPageIndex(dest[0]);
                            if (typeof idx === 'number' && idx >= 0) pageNum = idx + 1;
                        }
                    } catch (_) {}
                    if (pageNum !== null) {
                        items.push({
                            label: (entry.title || `Page ${pageNum}`).trim(),
                            page: pageNum,
                            level: Math.min(2, level),
                        });
                    }
                    if (entry.items && entry.items.length) {
                        await walk(entry.items, level + 1);
                    }
                }
            };
            if (outline && outline.length) {
                await walk(outline, 0);
            }
        } catch (_) {}

        if (items.length > 0) {
            window.LibreReaderNav.setTocItems(items, 'Chapters');
            return;
        }

        // Graceful fallback: generate evenly spaced page milestones when PDF has no outline
        const milestones = [{ label: 'Start of Document', page: 1, level: 0 }];
        if (totalPages > 1) {
            const step = Math.max(1, Math.ceil(totalPages / 16));
            for (let p = step + 1; p < totalPages; p += step) {
                milestones.push({ label: `Page ${p}`, page: p, level: 0 });
            }
            milestones.push({ label: 'End of Document', page: totalPages, level: 0 });
        }
        window.LibreReaderNav.setTocItems(milestones, 'Sections');
    }

    const popZoomIn = document.getElementById('pop-zoom-in');
    const popZoomOut = document.getElementById('pop-zoom-out');
    const popZoomFit = document.getElementById('pop-zoom-fit');
    if (popZoomIn) popZoomIn.addEventListener('click', zoomIn);
    if (popZoomOut) popZoomOut.addEventListener('click', zoomOut);
    if (popZoomFit) popZoomFit.addEventListener('click', zoomReset);

            if (pageNumInput) {
                pageNumInput.addEventListener('change', (e) => {
                    const p = parseInt(e.target.value, 10);
                    if (!isNaN(p)) {
                        if (window.LibreReaderNav) window.LibreReaderNav.jumpTo(p);
                        else scrollToPage(p);
                    }
                });
            }

    // 10. Mobile Touch Pinch-to-Zoom Gesture Engine
    let touchStartDist = 0;
    let touchStartScale = 1.0;
    let lastPinchScale = 1.0;
    let isPinching = false;

    if (viewerContainer) {
        viewerContainer.addEventListener('touchstart', (e) => {
            if (e.touches && e.touches.length === 2) {
                isPinching = true;
                touchStartDist = Math.hypot(
                    e.touches[0].clientX - e.touches[1].clientX,
                    e.touches[0].clientY - e.touches[1].clientY
                );
                touchStartScale = currentScale;
                lastPinchScale = currentScale;
            }
        }, { passive: true });

        viewerContainer.addEventListener('touchmove', (e) => {
            if (isPinching && e.touches && e.touches.length === 2 && touchStartDist > 0) {
                const currentDist = Math.hypot(
                    e.touches[0].clientX - e.touches[1].clientX,
                    e.touches[0].clientY - e.touches[1].clientY
                );
                const factor = currentDist / touchStartDist;
                lastPinchScale = Math.max(0.6, Math.min(3.5, touchStartScale * factor));
                if (pdfViewer) {
                    pdfViewer.style.transformOrigin = '50% 0';
                    pdfViewer.style.transform = `scale(${lastPinchScale / currentScale})`;
                }
            }
        }, { passive: true });

        const endPinch = () => {
            if (isPinching) {
                isPinching = false;
                if (pdfViewer) {
                    pdfViewer.style.transform = '';
                    pdfViewer.style.transformOrigin = '';
                }
                if (Math.abs(lastPinchScale - currentScale) > 0.05) {
                    setScale(lastPinchScale);
                }
                touchStartDist = 0;
            }
        };

        viewerContainer.addEventListener('touchend', endPinch, { passive: true });
        viewerContainer.addEventListener('touchcancel', endPinch, { passive: true });
    }

    // 11. Initialize Sub-Modules & Load Document
    window.ThemeManager.init();

    window.AnnotationManager.init({
        bookId,
        showToast,
        dismissAllPopovers,
        scrollToPage
    });

    window.TarsExplainer.init({
        bookId,
        showToast,
        dismissAllPopovers
    });

    pdfjsLib.getDocument({ url: fileUrl, cMapUrl: '/static/vendor/pdfjs/cmaps/', cMapPacked: true })
        .promise
        .then(async doc => {
            pdfDoc = doc;
            totalPages = doc.numPages;
            if (loaderDiv) loaderDiv.style.display = 'none';
            ProgressSync.updateHud(currentPage, totalPages);

            let estWidth = 700;
            let estHeight = 900;
            try {
                const firstPage = await doc.getPage(1);
                const unscaledViewport = firstPage.getViewport({ scale: 1.0 });
                nativePageWidth = unscaledViewport.width;
                nativePageHeight = unscaledViewport.height;

                // Auto-fit to mobile viewport width if on small/mobile screen (< 640px)
                if (viewerContainer && viewerContainer.clientWidth < 640) {
                    const pad = 16;
                    const availWidth = Math.max(280, viewerContainer.clientWidth - pad);
                    currentScale = Math.max(0.6, Math.min(2.5, availWidth / unscaledViewport.width));
                }

                const fpViewport = firstPage.getViewport({ scale: currentScale });
                estWidth = fpViewport.width;
                estHeight = fpViewport.height;
            } catch(e) {}

            const fragment = document.createDocumentFragment();
            for (let i = 1; i <= totalPages; i++) {
                const skeleton = createPageSkeleton(i, estWidth, estHeight);
                fragment.appendChild(skeleton);
                observer.observe(skeleton);
            }
            if (pdfViewer) pdfViewer.appendChild(fragment);

            window.AnnotationManager.fetchAnnotations();
            loadPdfOutline(doc);

            if (initialPage > 1) {
                setTimeout(() => {
                    restoringInitialPage = false;
                    scrollToPage(initialPage, { instant: true });
                }, 150);
            }
        })
        .catch(err => {
            console.error("[PDF Engine] Load error:", err);
            if (loaderDiv) loaderDiv.style.display = 'none';
            if (errorDiv) {
                errorDiv.style.display = 'block';
                errorDiv.innerText = "Fatal PDF Error: " + err.message;
            }
        });
})();
