# Libre-Library Improvement Plan

Status: **draft, awaiting approval.** Nothing in here has been implemented yet.
Baseline (2026-11-29): `python -m unittest discover -s tests` → **233 tests, all passing (130 s)**.

Stack: NiceGUI 3 (Quasar/Vue over a websocket, server-rendered in Python) + FastAPI routers,
MongoDB via Motor, ChromaDB + BM25 + cross-encoder RAG, llama.cpp local LLM, static
PDF/EPUB viewers in iframes. Deployed on a LAN, optionally exposed through ngrok.

## How this plan is run

These rules apply to every item. They come from the three guideline sets you asked for.

- **Karpathy guidelines.** Each item names a problem with file evidence, the smallest fix that
  fully solves it, and a **Verify** check. Work goes one item per commit, keeps the existing
  style, and leaves unrelated code alone. Tests pass before and after every commit.
- **Matt Pocock codebase design.** Restructure by making **deep modules**: a small interface
  with a lot of behaviour behind it, placed at a real seam and tested through that interface.
  The **deletion test** decides what to remove: if deleting a module makes complexity vanish,
  it was a pass-through. Every bug fix starts with a test that reproduces it (TDD at the seam).
- **UI UX Pro Max.** UI work follows its priority order: accessibility, then touch and
  interaction, performance, style consistency, layout and responsiveness, typography and
  color, animation, forms and feedback, navigation, then charts.

Priorities: **P0** must ship before the app is reachable by anyone untrusted. **P1** gives the
most value for the effort. **P2** is polish.

---

## Phase 0: Safety net (P0, small)

| ID | Item | Verify |
|----|------|--------|
| T1 | Raise Ruff from syntax checks only (`--select=E9,F63,F7,F82` in `.github/workflows/ci.yml`) to `F` (pyflakes) plus `B` (bugbear), and fix what it finds. Add `S` (bandit security rules) as a report-only job. | CI is green with the wider rule set. |
| T2 | Add a type checker (pyright, basic mode) scoped to `core/` first. Nothing in the repo is type-checked today. | `pyright core` runs clean in CI. |
| T3 | Add a dependency lockfile (`pip-compile` → `requirements.lock`) and `pip-audit` in CI. `requirements.txt` only has version ranges, so two installs can differ. | CI fails on a known-vulnerable pin. |
| T4 | Write a regression test for every P0 security item below **before** fixing it, so the test fails first. | New tests are red on `main` and green after the fix. |

---

## Phase 1: Critical security fixes (P0)

### S1. Reading-progress and annotation APIs trust a client-supplied `user_id` (IDOR)
- **Evidence:** `core/external_api/progress_router.py:18,37` and `core/external_api/annotations_router.py:40,58,86,108,123` take `user_id` from the request body or query string and use it as the owner. Nothing in the app checks the session on `/api/*` (only GZip and CORS middleware are registered, `main.py:42-52`). The viewers read it from their own URL (`static/pdf-viewer/script.js:17`, `static/epub-viewer/script.js:12`), and `ui/pages/reader_interface.py:674,685` puts it there. Institutional IDs are sequential (`YY-NNNNN`), so they are easy to guess.
- **Impact:** anyone who can reach the server, signed in or not, can read, export, edit and delete any user's highlights and notes, and overwrite their reading progress.
- **Fix:** one FastAPI dependency, `current_user`, that resolves the user from the server-side session. `protected_book_file` in `main.py` already does this through `is_user_authenticated()`. Every `/api/progress` and `/api/annotations` route uses it, and `user_id` is removed from the request models, the viewer URLs and the viewer JS.
- **Verify:** tests that (a) an anonymous request gets 401 and (b) user A cannot read, update or delete user B's annotation, even when sending B's id.

### S2. Anyone can sign up as Administrator, Librarian or Faculty
- **Evidence:** `ui/pages/auth.py:211-217` offers all four roles. The "admin security code" is optional and is only stored, in plaintext (`user_repository.py:508`). Nothing checks it anywhere.
- **Impact:** full privilege escalation from the public signup page.
- **Fix (decision D2):** self-signup creates **students only**. Staff accounts are created or promoted in the Admin console, or staff can submit a *role request* that an admin approves. Remove the `admin_code` field. The first admin is created with `tools/bootstrap_admin.py`, which already exists, instead of "first user to sign up becomes admin" (`auth.py:343`, which also races when two signups arrive at once).
- **Verify:** a test that a signup asking for `role=admin` produces a `student`. A test that the first signup on an empty database is not an admin.

### S3. Unauthenticated LLM endpoint
- **Evidence:** `annotations_router.py:152` (`/api/annotations/explain`) runs the local LLM with no auth and no rate limit.
- **Impact:** anyone can saturate the single inference lock (`llm_engine.py:47`) and stall the AI for everyone.
- **Fix:** require `current_user` (from S1), add a per-user rate limit (S6), and send it through the same queue as chat (P3).
- **Verify:** an anonymous call gets 401, and an 11th call within a minute gets 429.

### S4. CORS trusts every ngrok subdomain, with credentials allowed
- **Evidence:** `main.py:47` uses `allow_origin_regex` with `.*\.ngrok-free\.app` and `allow_credentials=True`. Any ngrok user's tunnel counts as a trusted origin.
- **Fix:** allow only the origins listed in `CORS_ALLOWED_ORIGINS` (put your own tunnel URL there). The app serves its own pages, so it may not need CORS at all: check that, and drop the middleware if nothing cross-origin uses it.
- **Verify:** a request with an `Origin` that is not on the list gets no `Access-Control-Allow-Origin` header back.

### S5. Role changes, account deletion and deactivation don't take effect until the user signs out
- **Evidence:** the role is copied into `app.storage.user` at login (`core/auth/jwt_handler.py:55-68`) and read from there afterwards (`get_current_user_role`). `UserAccount.is_active` and `token_version` are defined (`core/database/models.py:87-88`) but never used.
- **Fix:** sessions store only `user_id`, `session_version` and timestamps. The user and role are loaded from the database once per page or request (an indexed lookup, cheap) and rejected if the account is inactive or the version doesn't match. "Sign out everywhere" and admin demotion then just increment `session_version`.
- **Verify:** a test that after an admin demotes a user, that user's next request is refused the staff page.

### S6. No brute-force protection on login or on OPDS Basic auth
- **Evidence:** `auth.py:95-140` and `opds_router.py:14-50` check passwords with no throttling.
- **Fix:** a `login_attempts` collection with a TTL index. Throttle per identifier and per IP (for example, 5 failures → 30 s, growing up to 15 min), and show the same generic error whether the account exists or not. No new dependency is needed.
- **Verify:** a test that the 6th bad password inside a minute is refused even when the password is correct.

### S7. Password policy is weak and inconsistent
- **Evidence:** signup accepts 6 characters (`auth.py:302`, `user_repository.py:475`), the CLI tool requires 8 (seen in the test output), and passwords are `.strip()`ped before hashing, which silently changes them. bcrypt also ignores everything after 72 bytes.
- **Fix:** follow NIST 800-63B: at least 8 characters, a 72-byte maximum with a clear message, no stripping, and checking against a small offline list of common passwords. Put the rule in one function used by signup, change-password and the CLI tools.
- **Verify:** unit tests of that one function. All three callers use it.

### S8. Missing security headers
- **Fix:** a small middleware that sets `Content-Security-Policy` (start in report-only mode, because NiceGUI injects inline scripts), `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, and `frame-ancestors 'self'` (the reader iframes are same-origin). Add `Strict-Transport-Security` only when the request came in over HTTPS (ngrok).
- **Verify:** a test that checks the headers on `/login`.

### S9. Docker and Mongo exposure
- **Evidence:** `docker-compose.yml` publishes Mongo on `27017` with no authentication. The app container runs as root and ships `build-essential`, `cmake` and `git`.
- **Fix:** don't publish the Mongo port, enable Mongo auth with secrets from `.env`, use a multi-stage Dockerfile with a non-root user, and add a `HEALTHCHECK` against a new `/healthz` route.
- **Verify:** `docker compose up`, then `mongosh localhost:27017` from the host fails, and the container shows as healthy.

### S10. Lower-risk items
- Replace `python-jose` (unmaintained, with known CVEs). The JWT never leaves the server; it sits inside server-side NiceGUI storage. So for browser sessions it is a **pass-through that fails the deletion test**. Remove it once S5 lands. If OPDS Bearer tokens are needed, use per-user app passwords stored hashed, not JWTs.
- Prompt injection: text highlighted in the reader is pasted straight into the prompt (`annotations_router.py:166`). Wrap it in delimiters and treat it as data. The impact is low because there are no tools behind the LLM.
- Repo hygiene: the 33 MB `ngrok.exe` and `.ngrok.exe.old`, `libre_library.db`, `debug.log` and the `.docx` sit in the repo root. Most are git-ignored, but `.ngrok.exe.old` is not. Move them out or ignore them.

---

## Phase 2: Authentication and session redesign (P1)

### AU1. One deep `auth` module
Today auth logic is spread across `core/auth/jwt_handler.py`, `core/auth/entry_gate.py`, `ui/pages/auth.py` (which hashes passwords itself at line 341), `user_repository.authenticate_user`, `opds_router.check_opds_auth` (its own bcrypt check), and role lists copied into `main.py`, `components/sidebar.py` and `rbac_policy.py`.

Proposed **interface** (everything a caller needs to know):
```python
sign_in(identifier, password, *, shared_device: bool) -> User       # raises AuthError(user-safe message)
sign_out(*, everywhere: bool = False) -> None
current_user() -> User | None                                     # works in pages and FastAPI routes
require(permission: Permission) -> User                           # raises / redirects
register_student(form: SignupForm) -> User
change_password(user, old, new) -> None
```
Hidden behind it: bcrypt, the password policy (S7), throttling (S6), the session store and versioning (S5), and the tab-grant mechanism. Pages, routers and OPDS all go through this one **seam**. `rbac_policy.py` stays the single source of truth for who may do what.
- **Verify:** auth tests target this interface only, and no other module imports `bcrypt` (checked with grep in CI).

### AU2. Reloading the page signs you out (decision D1)
- **Evidence:** `core/auth/entry_gate.py:1-7` says this is intentional: "Reloads and new visits sign out." For a shared lab PC that is defensible. For students on their own phones it is the biggest daily annoyance in the app: a pull-to-refresh (which the app supports) or a closed tab means typing the password again.
- **Proposal:** keep sessions across reloads, with a 30-minute idle timeout and a 12-hour absolute limit. The login form gets a **"This is a shared computer"** checkbox that keeps today's strict per-tab behaviour. Also add "Sign out of all devices" on the profile page.
- **Verify:** the browser check (`browser_checks/auth_entry_browser`) is extended for both modes.

### AU3. Login and signup form UX
- Inputs use placeholders as their only labels (`auth.py:83`). Use visible labels, which also helps screen readers.
- Validation errors appear as toasts (`ui.notify`) that disappear. Show them inline under the field and keep what the user typed.
- Format the Institutional ID as the user types (insert the `YY-` hyphen automatically, accept it with or without the hyphen) instead of rejecting it (Tesler's law, Postel's law).
- Signup is one long form. Split it into two steps, account then program details (progressive disclosure, chunking). Students-only signup (S2) removes most of the role-specific fields.
- Show the password rules while the user types, with a strength hint.
- Password reset: there is no email on a campus LAN, so add a librarian or admin "reset password" action that issues a one-time code, and force a password change on next login.

---

## Phase 3: Architecture (P1)

| ID | Problem (evidence) | Fix | Verify |
|----|--------------------|-----|--------|
| AR1 | `core/database/mongo_manager.py` is about 700 lines of methods that just forward to the repositories (`get_book_by_id` → `self.books.get_book_by_id`, and so on). It even defines `get_reading_history` twice (lines 369 and 378). It is **shallow**: its interface is as large as everything behind it, and it fails the deletion test. | Callers use the repositories directly (`db.books`, `db.users` …). Migrate one repository per commit, then delete the forwarding methods. `MongoManager` keeps only connection lifecycle and index setup. | Tests pass after each repository. The forwarding methods for migrated repositories are gone. |
| AR2 | UI pages talk to the database directly: 17 `mongo_db.` calls in `ui/pages/chat.py`, 13 in `role_consoles.py`, 13 in `reader_interface.py`. Business rules (loan limits, progress status, requisition flow) end up inside UI code. | Move rules into `core/services/*`, only where a rule actually exists (circulation, progress, requisitions, auth). Plain reads can still go to repositories. Don't add a pass-through service layer. | Each moved rule gets a service-level test. The page shrinks. |
| AR3 | 15 routes in `main.py:144-300` repeat the same five lines (`check_auth`, `page_path`, `apply_theme`, a role check with hard-coded lists, `FloatingChat()`). | One `protected_page(path, permission=..., floating_chat=True)` decorator built on `rbac_policy`. Role lists then live in one place. | `main.py` routes are one line each. RBAC tests cover each route's permission. |
| AR4 | Two text-extraction modules: `core/ai_engine/text_extractor.py` (used by RAG) and `core/utils/text_extractor.py` (used by ingestion, summarizer and book details). The same file can be extracted differently for search than for summaries. | Merge them into one module and keep the better implementation of each format. | `tests/test_text_extractor.py` and `tests/test_resilient_rag_pipeline.py` both pass against the merged module. |
| AR5 | Re-export shims `ui/pages/{chat,planner,summarizer,book_details}_service.py`, and the root `smart_librarian.py`, which only cleanup scripts reference. | Point imports at `core/services/*` and delete the shims. Delete `smart_librarian.py` once it is confirmed unused. | Grep finds no imports. Tests pass. |
| AR6 | `core/config.py` reads every value twice: once with module-level `os.getenv` and once as a pydantic `Settings` field. | Keep only `Settings`. The model-file fallback becomes a validator. | `tests/test_config.py` passes. |
| AR7 | Very large page modules: `planner.py` 1112 lines, `chat.py` 885, `reader_interface.py` 836, `theme.py` 872 lines of CSS inside a Python string. | Split pages into section components under `components/<page>/`, the way `components/book_details/` already does. Move the CSS to `static/css/app.css`, which browsers can cache. | No behaviour change. Screenshots match before and after. |
| AR8 | `tools/` holds 30 scripts, many of them one-off (`force_migrate`, `fix_authors`, `debug_*`, `pack_for_gemini`). | Keep the supported ones (bootstrap_admin, manage_users, reindex_catalog, verify_system, audit_storage, reset_dev_data). Move one-off scripts to `tools/archive/` or delete them. | The README lists the supported tools only. |
| AR9 | Errors are often swallowed with `except Exception: pass` (for example `user_repository.py:686-690`, `app_startup.py`). | Log with context at warning level. Swallow only where the reason is written down. Add a request or session id to log lines. | Ruff `BLE001` / `S110` report-only count goes down. |

---

## Phase 4: Database (P1)

| ID | Problem (evidence) | Fix | Verify |
|----|--------------------|-----|--------|
| DB1 | Schema drift: each user stores `hashed_password` **and** `password_hash`, `name` **and** `full_name`, and `institutional_id` **and** `student_id` **and** `employee_id` (`user_repository.py:496-503`). Readers then fall back across all of them (`authenticate_user` checks three password fields). | Keep one canonical field each. A one-time migration copies values into it, and readers use only the canonical field. | The migration test runs on a fixture with legacy-shaped documents. |
| DB2 | Mixed time types: `time.time()` floats, naive `datetime.utcnow()` (`planner_repository.py:40,108`, deprecated in Python 3.12) and aware datetimes. Date math and sorting break across them. | Store UTC-aware BSON `datetime` everywhere and migrate existing fields. The telemetry fix in commit `7d541e2` shows this is already causing bugs. | A test that sorting across old and new documents is correct. |
| DB3 | Role casing differs: `models.py` uses `"Student"`, the database stores `"student"`. The Pydantic models are not used for writes at all, which are built from dict literals. | Validate writes through the models at the repository seam, so the database's trust boundary is in one place. | Repository tests pass a bad document and expect a rejection. |
| DB4 | All index creation is inline in `MongoManager.initialize()` (about 90 lines), with no record of schema version. Some indexes are redundant: the same compound key is created ascending and descending (`chats` session_id/timestamp at lines 99-100, `annotations` at 177-178), and Mongo can already walk an index in either direction. | A small `migrations/` package with numbered functions and a `schema_migrations` collection, run at startup. Drop the redundant indexes. No new dependency. | Running migrations twice is a no-op. `explain()` on the hot queries uses an index. |
| DB5 | Check-then-act races: signup checks for duplicates and then inserts, and the counter update and user insert are separate writes. Circulation must not let `max_active_loans` be exceeded under concurrent checkouts (needs a check). | Rely on unique indexes plus `DuplicateKeyError` (partly done already), and use conditional atomic updates (`find_one_and_update` with the limit in the filter). Run Mongo as a single-node replica set so multi-document transactions are available where truly needed. | A concurrency test with `asyncio.gather` of N checkouts never exceeds the limit (`tests/test_local_concurrency.py` already exists). |
| DB6 | Unbounded reads on every page load: `/books` loads up to 2000 books plus 1000 history rows into memory (`ui/pages/book_collection.py:114`), the planner loads 1000 books (`planner.py:555`), requisitions 500. Search is an unanchored case-insensitive regex (`book_repository.py:96`), which can't use an index. | Paginate and filter on the server (sorted by an indexed key, using range queries rather than large `skip`s), and use a Mongo `$text` index for catalog search. RAG search stays as it is. | `/books` time to first render is measured before and after with 5k seeded books. |
| DB7 | No retention policy: telemetry, login attempts, attendance and chat logs grow forever. | TTL indexes where the policy allows, and archiving for attendance (needed for FM-LIBS-009 accreditation, so archive rather than delete). Agree retention periods first (decision D5). | Index list shows the TTLs. |
| DB8 | Backups: there is a `backups/` folder but no restore procedure. | `tools/backup.py` (mongodump plus `data/books` and Chroma) and a documented restore that has been tested once. | A restore into an empty database brings the app up with the data. |

---

## Phase 5: Performance and responsiveness (P1)

NiceGUI renders on the server, so **every click is a websocket round trip**, and anything that blocks the event loop freezes the UI for *every* connected user.

| ID | Item | Verify |
|----|------|--------|
| PF1 | Audit for CPU-bound work on the event loop (PDF/EPUB extraction, OCR, cover rendering, embeddings, BM25 rebuilds). Run it in `asyncio.to_thread` at least, and move heavy extraction and OCR to a `ProcessPoolExecutor`, because threads still contend for the GIL. | Uvicorn's slow-callback warning (the "took 0.33 seconds" lines in the test log) stays quiet during an upload. |
| PF2 | LLM queue with feedback. There is a single inference lock (`llm_engine.py:47`), so the second user just waits with no sign of progress. Make it an explicit queue with a position ("You're 2nd in line, about 20 s"), a cancel button, and per-user limits. | Two browser sessions show a queue position and both finish. |
| PF3 | Server-side catalog paging (DB6), plus cover thumbnails: generate WebP at card size, use `loading="lazy"`, and set explicit width and height to prevent layout shift (CLS). | Lighthouse mobile: CLS below 0.1, LCP below 2.5 s on the LAN. |
| PF4 | Self-host the Inter font. It currently loads from Google Fonts (`ui/theme.py:15-17`), which fails on an offline LAN, leaks visits to a third party and delays text. | No external requests in the network panel. |
| PF5 | Cache busting. `/static` is cached for 30 days (`main.py:117`) without versioned filenames, so viewer JS stays stale after an update. Add `?v=<app version or file hash>` to asset URLs. | After a deploy the browser fetches the new JS without a hard refresh. |
| PF6 | Replace the 5-second attendance polling (`components/attendance/qr_pass.py:477`) with the existing `AttendanceEventBus` push. | Scanning a pass updates the student's screen in under 1 s with no polling timer. |
| PF7 | Measure first. Add timing logs to page builds and the RAG pipeline stages, and record a baseline before optimizing anything else. | A baseline table is committed to `docs/`. |

---

## Phase 6: Frontend foundation and design system (P1)

| ID | Problem (evidence) | Fix | Verify |
|----|--------------------|-----|--------|
| FE1 | 1,682 hard-coded Tailwind color classes across `ui/` and `components/` (`text-slate-500`, `bg-indigo-600` …). Dark mode is **forced off** (`ui/theme.py:863`), and about 40 lines of CSS exist only to undo Quasar's dark mode. | Semantic tokens as CSS variables (`--surface`, `--surface-raised`, `--text`, `--text-muted`, `--primary`, `--danger`, `--success`, `--border`) plus a handful of utility classes, migrated page by page. Dark mode then becomes a token swap. | A grep count of raw color classes goes down per page. Both themes are screenshot-checked. |
| FE2 | No shared UI building blocks, so each page restyles buttons, cards and headers. | A small set of house components in `components/ui/`: `Button` (primary/secondary/ghost/danger), `IconButton` (with a **required** `label` that becomes the aria-label and tooltip), `Card`, `PageHeader`, `EmptyState`, `StatTile`, `FormField` (label, help text, inline error). Only these. | New and edited pages use them, and review rejects raw equivalents. |
| FE3 | Design direction. Run UI UX Pro Max `--design-system` for "academic library, students, reading, AI assistant" and save it as `design-system/libre-library/MASTER.md`. Keep the current indigo brand unless the run gives a strong reason to change it. | MASTER.md exists and tokens match it. |
| FE4 | Typography: 211 uses of 9–11 px text. Set a type scale with a 16 px body, 14 px secondary text, 12 px minimum for metadata, and 1.5 line height. | Grep finds no `text-[9px]`, `text-[10px]` or `text-[11px]`. |
| FE5 | The favicon is an emoji (`main.py:314`) although an SVG icon already exists in `static/`. | Use `static/Libre-Library_icon.svg`. |

---

## Phase 7: Accessibility to WCAG 2.2 AA (P1, the top UI UX Pro Max priority)

| ID | Problem (evidence) | Fix |
|----|--------------------|-----|
| AX1 | About 60 icon-only buttons and only 3 `aria-label`s in the whole UI. | The `IconButton` from FE2 requires a label, then migrate every icon-only button. |
| AX2 | `text-slate-400` appears 119 times. On white it has a contrast ratio of about 2.6:1, below the 4.5:1 minimum. | The `--text-muted` token is set at 4.5:1 or better (slate-500 or darker on white). |
| AX3 | Placeholder-only labels and toast-only errors (see AU3). | `FormField` with a visible label, and errors linked to the field with `aria-describedby`. |
| AX4 | Streaming chat answers and toasts aren't announced to screen readers. | `aria-live="polite"` on the chat transcript and status areas. |
| AX5 | Landmarks and focus: no skip link, focus order not checked, dialogs may not trap and restore focus. | A skip-to-content link, `main`/`nav` landmarks, visible focus rings everywhere. Extend the existing `tests/test_keyboard_accessibility.py`. |
| AX6 | Touch targets: dense icon rows and chips smaller than 44×44 px. | A minimum 44 px hit area through the house components. |

**Verify for the whole phase:** an axe-core run with Playwright (Playwright is already used in `browser_checks/`) on every page in CI, with zero serious or critical violations.

---

## Phase 8: Responsive web design (P1)

Some groundwork exists already: safe-area insets, `100dvh`, a bottom nav, pull-to-refresh and skeleton loaders.

| ID | Item |
|----|------|
| RW1 | Use one set of breakpoints (Tailwind's 640/768/1024/1280, which `theme.py` already uses) and design mobile-first. Remove the duplicate `max-width` media blocks in `theme.py`. |
| RW2 | Wide tables (admin users, attendance logs, requisitions, loans) become stacked card lists below 768 px instead of scrolling sideways. |
| RW3 | Dialogs open full-screen on phones (`maximized` below 640 px), with the primary action fixed at the bottom within thumb reach. |
| RW4 | Fluid type and spacing with `clamp()` for page titles and hero areas. Content width stays at 65–75 characters for reading text. |
| RW5 | The reader on phones: controls auto-hide (tapping the centre already toggles them), there is a landscape layout, and pinch zoom is never disabled. |
| RW6 | **Verify:** Playwright screenshots at 320, 375, 768, 1024 and 1440 px widths with no horizontal overflow (`document.scrollingElement.scrollWidth <= innerWidth`), plus 200 % browser zoom (WCAG 1.4.10 reflow). |

---

## Phase 9: UX laws and design psychology, applied to concrete screens (P2)

| Principle | Where it applies in Libre-Library |
|-----------|-----------------------------------|
| **Hick's law** (more choices, slower decisions) | The librarian sidebar shows about 13 links (`components/sidebar.py:76-117`). Group them under *Library*, *Study* and *Operations*, and give each role's home page its top 3–4 tasks. |
| **Jakob's law** (people expect what other sites do) | Use plain names: "Library Archive" → "Catalog", "Ingest & Upload" → "Add books", "Entrance & Pass Terminal" → "Gate scanner". Put search at the top of the catalog. |
| **Fitts's law** (big, close targets are faster) | 44 px targets, the primary action in the bottom thumb zone on mobile, at most 5 bottom-nav items. |
| **Miller's law / chunking** | Two-step signup (AU3), and grouped fields on the requisition form. |
| **Doherty threshold** (respond within 400 ms) | Optimistic updates for favorite, shelf and task toggles. Skeletons for anything slower (they exist already). Queue feedback for the AI (PF2). |
| **Zeigarnik effect** (unfinished tasks stick in memory) | Home leads with "Continue reading" cards showing progress, and the next unfinished planner task. |
| **Goal-gradient effect** (effort rises near the goal) | Progress bars on books and decks, and "3 pages to finish chapter". |
| **Peak-end rule** (people remember the peak and the end) | A small celebration when a book or deck is finished, and an end-of-session summary in the planner. |
| **Von Restorff effect** (the different thing stands out) | One visually dominant primary button per screen. Secondary actions are ghost or outline. |
| **Tesler's law / Postel's law** (the system absorbs complexity; accept liberal input) | Format IDs as typed, accept ID, username or email at login (already supported), and accept dates in a forgiving way. |
| **Loss aversion and reminders** | "Due in 2 days — Renew" as a one-tap action on loans, rather than an overdue warning after the fact. |
| **Social proof** | "Popular in BSCS this week", from the analytics data that already exists. |
| **Default effect** | Good defaults for reader theme, font size and the planner's due dates. |
| **Error prevention (Nielsen)** | Undo toasts instead of confirmation dialogs for things that can be reversed (deleting an annotation or task). Confirmation dialogs only for things that can't (purging a catalog title). |
| **Ethics** | Streaks and celebrations stay encouraging, with no guilt messages, no dark patterns, and an option to switch them off. |

---

## Phase 10: Quality-of-life improvements (P2)

- Staying signed in across reloads (AU2). This is the single biggest QoL win.
- A command palette and global search on **Ctrl+K** (searching books, pages and actions). `static/js/keyboard_navigation.js` already has a shortcut layer to build on, plus a `?` overlay listing the shortcuts.
- Coming back to the catalog keeps the filters, sort order and scroll position (store them in the URL query, which also makes them shareable).
- Empty states that say what to do next ("No books yet — Add books" for staff, "Ask a librarian" for students).
- A connection-lost banner with automatic reconnect status, since NiceGUI needs its websocket.
- Dark mode (after FE1), following the system setting with a manual override.
- Notifications inside the app for due loans, requisition decisions and finished indexing.
- Admin: CSV bulk import of users, staff-issued password resets (AU3), and a role-request queue (S2).
- Reader: a "jump to my last highlight" control, and exporting annotations (this exists; it gets a visible button).

---

## Decisions needed before implementation

| # | Decision | Recommendation |
|---|----------|----------------|
| D1 | Should a page reload sign the user out? | Keep sessions across reloads with an idle timeout. Keep today's strict mode as a "shared computer" checkbox. |
| D2 | How do staff get their roles? | Students self-register. Staff roles come only from admin promotion or an approved role request. |
| D3 | Is the app reachable from the internet (ngrok) in real use, or LAN only? | If ngrok is used, S1–S6 and S8 must ship before the next exposure. |
| D4 | Is dark mode in scope? | Yes, but after the tokens (FE1); it is nearly free at that point. |
| D5 | How long are attendance, telemetry and chat logs kept? | Attendance: archive by school year (needed for accreditation). Telemetry: 1 year. Chat: until the user deletes it. |

## Suggested order and size

1. **Phase 0 + Phase 1 (S1–S7)**: about 1–2 weeks, and it blocks everything else. AU1 (the auth module) is built *as part of* S1, S5 and S6, because they all need the same seam.
2. **AU2–AU3 and AR3**: the session decision, the form UX, and the route decorator.
3. **Phase 4 (DB1–DB5)** with migrations, then **AR1–AR2**: these benefit from the cleaner schema.
4. **Phase 5**: measure (PF7) first.
5. **Phases 6 → 7 → 8**: tokens and components first, then migrate page by page; each page gets its accessibility and responsive pass as it is migrated.
6. **Phases 9–10**: polish, page by page, using the screen list above.

Each step is its own commit (or PR), with tests passing before and after.
