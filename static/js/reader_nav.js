/**
 * Libre Reader - Shared Handheld-First Navigation Controller
 * Powers the bottom progress scrubber, tap-to-jump sheet, jump-back undo pill,
 * and Contents (Chapters / Outline / Milestones) drawer across PDF and EPUB.
 */
(function() {
    'use strict';

    const state = {
        page: 1,
        total: 1,
        pct: 0,
        cfi: null,
        chapterHref: null,
        isScrubbing: false,
        tocItems: [],
        jumpBack: null,
        jumpBackTimer: null,
        callbacks: null,
        initialized: false,
    };

    function el(id) {
        return document.getElementById(id);
    }

    function clampPage(val) {
        const n = parseInt(val, 10);
        if (isNaN(n)) return state.page;
        return Math.max(1, Math.min(Math.max(1, state.total), n));
    }

    function parsePageInput(raw) {
        const digits = String(raw == null ? '' : raw).replace(/[^\d]/g, '');
        if (!digits) return null;
        return clampPage(parseInt(digits, 10));
    }

    function calcPct(page, total) {
        if (total <= 1) return 100;
        return Math.max(0, Math.min(100, Math.round(((page - 1) / (total - 1)) * 100)));
    }

    function matchChapterForPage(pageNum) {
        if (!state.tocItems.length) return '';
        let best = '';
        for (let i = 0; i < state.tocItems.length; i++) {
            const item = state.tocItems[i];
            if (typeof item.page === 'number' && item.page <= pageNum) {
                best = item.label;
            }
        }
        return best;
    }

    function setScrubberVisual(page, total) {
        const scrubber = el('page-scrubber');
        const pct = calcPct(page, total);
        if (scrubber) {
            scrubber.min = '1';
            scrubber.max = String(Math.max(1, total));
            scrubber.value = String(Math.max(1, Math.min(Math.max(1, total), page)));
            scrubber.style.setProperty('--scrub-pct', `${pct}%`);
            scrubber.setAttribute('aria-valuemin', '1');
            scrubber.setAttribute('aria-valuemax', String(Math.max(1, total)));
            scrubber.setAttribute('aria-valuenow', String(page));
            scrubber.setAttribute('aria-valuetext', `Page ${page} of ${total} (${pct}%)`);
        }
        const tooltip = el('scrubber-tooltip');
        if (tooltip) {
            tooltip.style.setProperty('--scrub-pct', `${pct}%`);
            const chap = matchChapterForPage(page);
            tooltip.textContent = chap
                ? `Page ${page} · ${pct}% · ${chap}`
                : `Page ${page} of ${total} · ${pct}%`;
        }
    }

    function showJumpBack(origin) {
        if (!origin || !origin.page) return;
        state.jumpBack = { page: origin.page, cfi: origin.cfi || null };

        const pill = el('jump-back-pill');
        const btn = el('jump-back-btn');
        const popReturn = el('jump-popover-return');

        const label = `↩ Return to p. ${origin.page}`;
        if (btn) btn.textContent = label;
        if (popReturn) {
            popReturn.textContent = label;
            popReturn.classList.add('visible');
        }
        if (pill) {
            pill.classList.add('visible');
            if (state.jumpBackTimer) clearTimeout(state.jumpBackTimer);
            state.jumpBackTimer = setTimeout(() => {
                pill.classList.remove('visible');
            }, 6500);
        }
    }

    function hideJumpBackPill() {
        const pill = el('jump-back-pill');
        if (pill) pill.classList.remove('visible');
        if (state.jumpBackTimer) {
            clearTimeout(state.jumpBackTimer);
            state.jumpBackTimer = null;
        }
    }

    function clearJumpBack() {
        state.jumpBack = null;
        hideJumpBackPill();
        const popReturn = el('jump-popover-return');
        if (popReturn) popReturn.classList.remove('visible');
    }

    function performJump(targetPage, opts) {
        if (!state.callbacks || !state.callbacks.onJumpPage) return;
        const current = state.callbacks.getCurrentState
            ? state.callbacks.getCurrentState()
            : { page: state.page, total: state.total, cfi: state.cfi };
        const originPage = current.page || state.page;
        const clamped = clampPage(targetPage);

        if ((!opts || !opts.skipHistory) && Math.abs(clamped - originPage) >= 5) {
            showJumpBack({ page: originPage, cfi: current.cfi || state.cfi });
        }
        state.callbacks.onJumpPage(clamped);
    }

    function performJumpBack() {
        if (!state.jumpBack || !state.callbacks) return;
        const target = state.jumpBack;
        clearJumpBack();
        closeJumpPopover();
        if (state.callbacks.onJumpBack) {
            state.callbacks.onJumpBack(target);
        } else if (state.callbacks.onJumpPage) {
            state.callbacks.onJumpPage(target.page);
        }
    }

    function closeExternalDrawers() {
        const annDrawer = el('annotations-drawer');
        if (annDrawer) annDrawer.classList.remove('open');
        const appPop = el('appearance-popover');
        if (appPop) appPop.style.display = 'none';
    }

    function openJumpPopover() {
        closeTocDrawer();
        closeExternalDrawers();
        const pop = el('jump-popover');
        const backdrop = el('jump-backdrop');
        const input = el('jump-page-input');
        const totalBadge = el('jump-total-badge');
        if (totalBadge) totalBadge.textContent = `${state.total} pages`;
        if (input) {
            input.value = '';
            input.placeholder = `Page ${state.page} of ${state.total}`;
        }
        if (pop) pop.classList.add('open');
        if (backdrop) backdrop.classList.add('open');
        const trigger = el('page-jump-trigger');
        if (trigger) trigger.setAttribute('aria-expanded', 'true');
        if (input && (!window.matchMedia || window.matchMedia('(pointer: fine)').matches)) {
            setTimeout(() => {
                try {
                    input.focus({ preventScroll: true });
                } catch (_) {}
            }, 220);
        }
    }

    function closeJumpPopover() {
        const pop = el('jump-popover');
        const backdrop = el('jump-backdrop');
        if (pop) pop.classList.remove('open');
        if (backdrop) backdrop.classList.remove('open');
        const trigger = el('page-jump-trigger');
        if (trigger) trigger.setAttribute('aria-expanded', 'false');
    }

    function toggleJumpPopover() {
        const pop = el('jump-popover');
        if (pop && pop.classList.contains('open')) closeJumpPopover();
        else openJumpPopover();
    }

    function openTocDrawer() {
        closeJumpPopover();
        closeExternalDrawers();
        const drawer = el('toc-drawer');
        const backdrop = el('toc-backdrop');
        if (drawer) drawer.classList.add('open');
        if (backdrop) backdrop.classList.add('open');
        const btn = el('toc-drawer-toggle');
        if (btn) btn.setAttribute('aria-expanded', 'true');
    }

    function closeTocDrawer() {
        const drawer = el('toc-drawer');
        const backdrop = el('toc-backdrop');
        if (drawer) drawer.classList.remove('open');
        if (backdrop) backdrop.classList.remove('open');
        const btn = el('toc-drawer-toggle');
        if (btn) btn.setAttribute('aria-expanded', 'false');
    }

    function toggleTocDrawer() {
        const drawer = el('toc-drawer');
        if (drawer && drawer.classList.contains('open')) closeTocDrawer();
        else openTocDrawer();
    }

    function closeAll() {
        closeJumpPopover();
        closeTocDrawer();
    }

    function renderTocList(filterText) {
        const list = el('toc-list');
        if (!list) return;
        const query = (filterText || '').trim().toLowerCase();
        const items = query
            ? state.tocItems.filter((item) => (item.label || '').toLowerCase().includes(query))
            : state.tocItems;

        list.innerHTML = '';
        if (!items.length) {
            const empty = document.createElement('div');
            empty.className = 'toc-empty';
            empty.textContent = query ? 'No matching sections found.' : 'No sections available.';
            list.appendChild(empty);
            return;
        }

        const frag = document.createDocumentFragment();
        items.forEach((item) => {
            const btn = document.createElement('button');
            btn.type = 'button';
            const level = Math.min(2, Math.max(0, item.level || 0));
            btn.className = `toc-item${level > 0 ? ` toc-level-${level}` : ''}`;
            if (item.href) btn.setAttribute('data-toc-href', item.href);
            if (typeof item.page === 'number') btn.setAttribute('data-toc-page', String(item.page));

            const labelSpan = document.createElement('span');
            labelSpan.className = 'toc-item-label';
            labelSpan.textContent = item.label || 'Untitled section';
            btn.appendChild(labelSpan);

            if (typeof item.page === 'number' && item.page > 0) {
                const pageSpan = document.createElement('span');
                pageSpan.className = 'toc-item-page';
                pageSpan.textContent = `p. ${item.page}`;
                btn.appendChild(pageSpan);
            }

            btn.addEventListener('click', () => {
                const current = state.callbacks && state.callbacks.getCurrentState
                    ? state.callbacks.getCurrentState()
                    : { page: state.page, cfi: state.cfi };
                const originPage = current.page || state.page;
                const targetPage = typeof item.page === 'number' ? item.page : null;
                if (targetPage === null || Math.abs(targetPage - originPage) >= 5) {
                    showJumpBack({ page: originPage, cfi: current.cfi || state.cfi });
                }
                closeTocDrawer();
                if (state.callbacks && state.callbacks.onJumpToc) {
                    state.callbacks.onJumpToc(item);
                } else if (targetPage !== null) {
                    performJump(targetPage, { skipHistory: true });
                }
            });

            frag.appendChild(btn);
        });
        list.appendChild(frag);
        highlightActiveToc();
    }

    function highlightActiveToc() {
        const list = el('toc-list');
        if (!list) return;
        const buttons = list.querySelectorAll('.toc-item');
        let activeBtn = null;
        buttons.forEach((btn) => {
            btn.classList.remove('active');
            const href = btn.getAttribute('data-toc-href');
            const pageAttr = btn.getAttribute('data-toc-page');
            if (state.chapterHref && href && (state.chapterHref === href || state.chapterHref.endsWith(href) || href.endsWith(state.chapterHref))) {
                activeBtn = btn;
            } else if (pageAttr) {
                const p = parseInt(pageAttr, 10);
                if (!isNaN(p) && p <= state.page) activeBtn = btn;
            }
        });
        if (activeBtn) activeBtn.classList.add('active');
    }

    function bindEvents() {
        const prevBtn = el('prev');
        const nextBtn = el('next');
        if (prevBtn) {
            prevBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                if (state.callbacks && state.callbacks.onPrev) state.callbacks.onPrev();
            });
        }
        if (nextBtn) {
            nextBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                if (state.callbacks && state.callbacks.onNext) state.callbacks.onNext();
            });
        }

        const trigger = el('page-jump-trigger');
        if (trigger) {
            trigger.addEventListener('click', (e) => {
                e.stopPropagation();
                toggleJumpPopover();
            });
        }

        const jumpBackdrop = el('jump-backdrop');
        if (jumpBackdrop) jumpBackdrop.addEventListener('click', closeJumpPopover);
        const jumpClose = el('jump-close-btn');
        if (jumpClose) jumpClose.addEventListener('click', closeJumpPopover);

        function submitJump() {
            const pop = el('jump-popover');
            if (!pop || !pop.classList.contains('open')) return;
            const input = el('jump-page-input');
            const target = input ? parsePageInput(input.value) : null;
            if (input) {
                try { input.blur(); } catch (_) {}
            }
            closeJumpPopover();
            if (target !== null) {
                performJump(target);
            }
        }

        const jumpForm = el('jump-form');
        if (jumpForm) {
            jumpForm.addEventListener('submit', (e) => {
                e.preventDefault();
                submitJump();
            });
        }

        const jumpGoBtn = el('jump-go-btn');
        if (jumpGoBtn) {
            jumpGoBtn.addEventListener('pointerdown', (e) => {
                if (e.pointerType === 'touch' || e.button === 0) {
                    e.preventDefault();
                    e.stopPropagation();
                    submitJump();
                }
            });
            jumpGoBtn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                submitJump();
            });
        }

        const jumpInput = el('jump-page-input');
        if (jumpInput) {
            jumpInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.keyCode === 13) {
                    e.preventDefault();
                    submitJump();
                }
            });
        }

        document.querySelectorAll('[data-jump-action]').forEach((btn) => {
            btn.addEventListener('pointerdown', (e) => {
                e.preventDefault();
            });
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const action = btn.getAttribute('data-jump-action');
                const input = el('jump-page-input');
                if (input) {
                    try { input.blur(); } catch (_) {}
                }
                closeJumpPopover();
                if (action === 'start') performJump(1);
                else if (action === 'end') performJump(state.total);
                else if (action === 'minus10') performJump(Math.max(1, state.page - 10));
                else if (action === 'plus10') performJump(Math.min(state.total, state.page + 10));
            });
        });

        const jumpBackBtn = el('jump-back-btn');
        if (jumpBackBtn) jumpBackBtn.addEventListener('click', performJumpBack);
        const jumpBackDismiss = el('jump-back-dismiss');
        if (jumpBackDismiss) jumpBackDismiss.addEventListener('click', hideJumpBackPill);
        const popReturn = el('jump-popover-return');
        if (popReturn) {
            popReturn.addEventListener('pointerdown', (e) => {
                e.preventDefault();
            });
            popReturn.addEventListener('click', performJumpBack);
        }

        // Scrubber touch & pointer handling (zero-lag preview while dragging, commit on release)
        const scrubber = el('page-scrubber');
        const tooltip = el('scrubber-tooltip');
        if (scrubber) {
            const startScrub = (e) => {
                e.stopPropagation();
                state.isScrubbing = true;
                if (tooltip) tooltip.classList.add('visible');
                setScrubberVisual(clampPage(scrubber.value), state.total);
            };
            const moveScrub = (e) => {
                e.stopPropagation();
                state.isScrubbing = true;
                if (tooltip) tooltip.classList.add('visible');
                setScrubberVisual(clampPage(scrubber.value), state.total);
            };
            const finishScrub = (e) => {
                if (e) e.stopPropagation();
                if (!state.isScrubbing) return;
                state.isScrubbing = false;
                if (tooltip) tooltip.classList.remove('visible');
                const target = clampPage(scrubber.value);
                performJump(target);
            };

            scrubber.addEventListener('pointerdown', startScrub);
            scrubber.addEventListener('touchstart', startScrub, { passive: true });
            scrubber.addEventListener('input', moveScrub);
            scrubber.addEventListener('change', finishScrub);
            scrubber.addEventListener('pointerup', finishScrub);
            scrubber.addEventListener('touchend', finishScrub, { passive: true });
            scrubber.addEventListener('touchcancel', () => {
                state.isScrubbing = false;
                if (tooltip) tooltip.classList.remove('visible');
                setScrubberVisual(state.page, state.total);
            }, { passive: true });
        }

        // Contents drawer bindings
        const tocToggle = el('toc-drawer-toggle');
        if (tocToggle) {
            tocToggle.addEventListener('click', (e) => {
                e.stopPropagation();
                toggleTocDrawer();
            });
        }
        const tocClose = el('toc-close-btn');
        if (tocClose) tocClose.addEventListener('click', closeTocDrawer);
        const tocBackdrop = el('toc-backdrop');
        if (tocBackdrop) tocBackdrop.addEventListener('click', closeTocDrawer);

        const tocSearch = el('toc-search');
        if (tocSearch) {
            tocSearch.addEventListener('input', (e) => {
                renderTocList(e.target.value);
            });
        }

        // Global navigation shortcuts
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                closeAll();
                return;
            }
            if (e.target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) || e.target.isContentEditable)) {
                return;
            }
            if (e.key === 'Home') {
                e.preventDefault();
                performJump(1);
            } else if (e.key === 'End') {
                e.preventDefault();
                performJump(state.total);
            } else if (e.key === 'g' || e.key === 'G') {
                e.preventDefault();
                openJumpPopover();
            } else if (e.key === 'c' || e.key === 'C') {
                e.preventDefault();
                toggleTocDrawer();
            }
        });
    }

    window.LibreReaderNav = {
        init(callbacks) {
            state.callbacks = callbacks || {};
            if (!state.initialized) {
                state.initialized = true;
                bindEvents();
            }
        },

        updateState(next) {
            if (!next) return;
            if (typeof next.total === 'number' && next.total >= 1) state.total = next.total;
            if (typeof next.page === 'number' && next.page >= 1) state.page = Math.min(state.total, next.page);
            state.pct = typeof next.pct === 'number' ? next.pct : calcPct(state.page, state.total);
            if (next.cfi !== undefined) state.cfi = next.cfi;
            if (next.chapterHref !== undefined) state.chapterHref = next.chapterHref;

            const pageInfo = el('page-info');
            if (pageInfo) {
                pageInfo.textContent = `Page ${state.page} of ${state.total} (${state.pct}%)`;
            }
            if (!state.isScrubbing) {
                setScrubberVisual(state.page, state.total);
            }
            const prevBtn = el('prev');
            const nextBtn = el('next');
            if (prevBtn) prevBtn.disabled = state.page <= 1;
            if (nextBtn) nextBtn.disabled = state.page >= state.total;
            highlightActiveToc();
        },

        setTocItems(items, subtitleLabel) {
            state.tocItems = Array.isArray(items) ? items : [];
            const badge = el('toc-count-badge');
            if (badge) {
                badge.textContent = subtitleLabel
                    ? `${subtitleLabel} (${state.tocItems.length})`
                    : String(state.tocItems.length);
            }
            const search = el('toc-search');
            renderTocList(search ? search.value : '');
        },

        jumpTo(pageNum) {
            performJump(pageNum);
        },

        openJumpPopover,
        closeJumpPopover,
        toggleTocDrawer,
        closeAll,

        setImmersive(active) {
            document.body.classList.toggle('reader-immersive', !!active);
            if (active) closeAll();
        },
    };
})();
