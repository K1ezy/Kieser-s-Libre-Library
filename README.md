<div align="center">

<img src="static/default_nemsu_cover.jpg" alt="North Eastern Mindanao State University — Libre-Library Banner" width="100%" />

# Libre-Library
### Offline-First Digital Library Management, E-Learning Archive & Local AI Research Workstation

![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)
![NiceGUI](https://img.shields.io/badge/NiceGUI-3.4%2B-5898D4?logo=vue.js&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-7.0%20%2B%20Motor-47A248?logo=mongodb&logoColor=white)
![SQLite](https://img.shields.io/badge/Telemetry-SQLite%20WAL%20%2B%20Mirror-003B57?logo=sqlite&logoColor=white)
![ChromaDB](https://img.shields.io/badge/RAG-ChromaDB%20%2B%20BM25%20%2B%20ONNX-FF6F00)
![Local LLM](https://img.shields.io/badge/Local%20AI-Qwen%202.5%20%7C%20Gemma%204%20%2B%20RapidOCR-7C3AED)
![Docker](https://img.shields.io/badge/Docker-Compose%20Ready-2496ED?logo=docker&logoColor=white)
![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Academic](https://img.shields.io/badge/NEMSU-BSCS--4C%20Capstone-B91C1C)
![License](https://img.shields.io/badge/License-MIT-0EA5E9)

**North Eastern Mindanao State University (NEMSU) — Tandag Campus**<br/>
*Department of Computer Studies · CS 413: Software Engineering 2*<br/>
**Research Team:** Emmanuel Amista · Kieser Loren · Kenneth Pañares · Josepito Quezada<br/>
**Project Adviser:** Dr. Cherly B. Sardovia

[Overview](#overview) · [App Preview](#application-preview) · [Core Modules](#core-modules--routes) · [RBAC & Quotas](#rbac--circulation-policy) · [Architecture](#4-tier-architecture) · [Security & Durability](#security-privacy--data-durability) · [ISO/IEC 25010 & SRS](#isoiec-25010--academic-srs-alignment) · [Getting Started](#getting-started) · [Testing & CI](#testing-browser-checks--ci) · [OPDS Feed](#opds-12-e-reader-feed)

</div>

---

## Overview

**Libre-Library** is a self-hosted, 100% offline-capable digital library management system, academic learning archive, and local AI research workstation engineered for **North Eastern Mindanao State University (NEMSU) – Tandag Campus**.

Built to solve university library operational bottlenecks—doorway logbook queues, fragmented multi-format academic files, uncoordinated textbook requests, unmonitored reading progress, and cloud privacy concerns under **RA 10173 (Philippine Data Privacy Act)**—Libre-Library unifies six core pillars in one responsive desktop and handheld web application:

| Pillar | What It Delivers |
| :--- | :--- |
| **Digital Archive & Reader** | Multi-format ingestion (PDF, EPUB, DOCX, PPTX, TXT, MD), bundled 100% offline PDF.js & EPUB.js readers, handheld progress scrubber & tap-to-jump sheet, Contents/Outline drawer, universal centered EPUB covers, 4 reader themes, synced progress/CFI, 4-color highlights, sticky notes, and Markdown study guide export. |
| **Offline AI & Study Suite** | Local **TARS** RAG librarian (Qwen 2.5 3B / Gemma 4 E4B + ChromaDB + BM25 + CrossEncoder/ONNX), clickable citation deep-linking, syllabus-scoped search, extract-first TF-IDF + MMR + RapidOCR summarizer, and a **Topic-First Study Planner** with offline Multiple Choice Q&A & 3D Flashcards. |
| **Contactless QR Gate** | Sub-200ms camera/barcode turnstile station (`html5-qrcode` bundled offline), PHT midnight auto-expiry, 15s symmetrical cooldown, per-ID concurrency locks, departure overdue alerts, and staff-only FM-LIBS-009 CSV exports. |
| **Patron & Faculty Workflows** | Role-adaptive Student Book Requests (`Online`/`Physical`/`Either`, `+1` upvotes, duplicate check, 5-pending quota) alongside Faculty Curriculum Requisitions (budget calculator, 5-stage tracker, FM-LIBS-002 export, catalog linking). |
| **Identity, Profile & Telemetry** | Default NEMSU cover banner, Cropper.js photo & cover studio with handheld long-press controls, read-only shareable member view (`/profile/{user_id}`), **Solid-3D clockwise 360° Physical ID Inspector** with a 5-layer anti-extraction shield, and tamper-resistant WAL SQLite + MongoDB activity heatmap & JSON export. |
| **Governance & Reliability** | 4-tier RBAC circulation policy, instant SSR auth gate, 5-minute mobile reconnect window, 24h cache-busted cover caching, `libre-static-v2` PWA Service Worker, parallel Windows launcher (`start_app.bat`), OPDS 1.2 syndication, Docker Compose deployment, and automated unit + Playwright CI checks. |

---

## Application Preview

Below is a visual walkthrough of Libre-Library's live interface across reading, local AI research, study planning, campus library operations, and member identity.

### 1. Home Dashboard (`/`)
<img src="docs/screenshots/home-dashboard.png" alt="Libre-Library Home Dashboard showing personalized greeting, Continue Reading cards, Quick Actions, and Recent Additions" width="100%" />

> **What you are seeing:** The signed-in landing workspace greets the member by name and surfaces active reading sessions under **Continue Reading** (*The Witcher – Crossroads of Ravens* and *Project Hail Mary*) with one-click **Details** and **Resume Reading** buttons. Directly below are four quick-launch shortcuts (**TARS AI Librarian**, **Study Planner**, **Library Pass**, and **Catalog**) followed by the **Recent Additions** cover shelf.

---

### 2. Library Catalog (`/books`)
<img src="docs/screenshots/library-catalog.png" alt="Libre-Library Catalog grid displaying multi-format PDF and EPUB books with cover art, format badges, and reading progress bars" width="100%" />

> **What you are seeing:** The MongoDB-paginated **Library Catalog** renders a responsive multi-column grid of academic modules, textbooks, and novels. Each card displays a cached book cover, a color-coded format badge (**PDF**, **EPUB**, **DOCX**, **PPTX**), author and campus metadata, and an inline reading progress bar (e.g., `2%`, `3%`) for titles currently in progress.

---

### 3. Book Details & Circulation (`/book/{book_id}`)
<img src="docs/screenshots/book-details.png" alt="Book Details view for The Witcher - Crossroads of Ravens with Read Now, Borrow Physical Copy, Download EPUB, Reading Status, metadata chips, and synopsis" width="100%" />

> **What you are seeing:** The dedicated **Book Details** page combines digital and physical circulation controls in one place. On the left are the high-resolution cover (tappable for a full-viewport lightbox preview), **Read Now**, **Borrow Physical Copy**, **Download EPUB**, and a live **Reading Status** tracker (`Currently Reading · Page 61 of 290 · 21%`). On the right are structured metadata chips (format, language, page count, estimated read time, file size), subject tags, a scrollable synopsis, and document-scoped **AI Tools** shortcuts.

---

### 4. Universal Offline Reader (`/read/{book_id}`)
<img src="docs/screenshots/universal-reader.png" alt="Universal Offline EPUB Reader showing full-bleed cover, Contents drawer button, Notes, Light theme switcher, and bottom progress scrubber dock" width="100%" />

> **What you are seeing:** The 100% offline in-browser **Universal Reader** (powered by locally bundled **EPUB.js** and **PDF.js** with zero CDN dependencies). The top toolbar gives instant access to the **Contents** (chapter/outline) drawer, **Notes & Highlights**, **Appearance & Themes** (`Light`, `Sepia`, `Dark`, `OLED Black`), and Fullscreen mode. At the bottom is the handheld-first navigation dock with compact `‹` / `›` buttons, a tappable `Page 1 of 290 (0%) ▾` jump sheet (with `Start`, `±10`, `End`, numeric keypad, and `Return to previous page` pill), and a smooth progress scrubber.

---

### 5. TARS Local AI Librarian (`/chat`)
<img src="docs/screenshots/tars-ai-librarian.png" alt="TARS AI Librarian chat interface displaying hybrid RAG answers, clickable Sources & Citations pills, catalog-verified synopsis, and scope menu" width="100%" />

> **What you are seeing:** **TARS** is Libre-Library's private, local-first AI research assistant. Every response is grounded in the library's hybrid RAG index (ChromaDB + BM25 + CrossEncoder + verified catalog records) and renders clickable **Sources & Citations** chips (such as `CS Cryptography (p.1)`–`(p.7)`) that deep-link directly into the exact cited page in the reader. Users can switch retrieval scopes (**Library-wide**, single book, or course syllabus), listen via TTS, copy responses, or export the conversation to Markdown.

---

### 6. Extract-First Document Summarizer & Offline OCR (`/summarizer`)
<img src="docs/screenshots/document-summarizer.png" alt="Document Summarizer studio with Library Book and Image/Notes OCR tabs, page range controls, and Study Summary Output canvas" width="100%" />

> **What you are seeing:** The two-pane **Document Summarizer** studio lets students pick any **Library Book** (full book or custom page range) or switch to **Image / Notes OCR** to scan lecture slides, handouts, and textbook photos (`PNG`, `JPG`, `WebP`) offline via **RapidOCR**. Its extract-first **TF-IDF + MMR** engine produces instant, deterministic summaries with clickable `[p. N]` page citations and optional local **TARS AI Polish**.

---

### 7. Topic-First Study Planner (`/planner`)
<img src="docs/screenshots/study-planner.png" alt="Study Planner hub showing compact 3-row topic cards with target dates, Q&A counts, last score badges, and side-by-side state-aware Q&A and Flashcards buttons" width="100%" />

> **What you are seeing:** The refactored **Study Planner** organizes revision around a single primary container—**Your Study Topics**—with a unified **`+ New Topic`** button in the header (supporting empty topics or immediate document attachment). Each compact 3-row topic card displays the topic title and delete button, an inline metadata strip (optional target date, `10 Q&A`, `Last: 20%`, or `No study sets yet`), and side-by-side state-aware action buttons (`Q&A` / `+ Q&A` and `Flashcards` / `+ Flashcards`) that either launch saved decks or open the offline generator bound directly to that topic.

---

### 8. Book Requests & Curriculum Requisitions (`/requisitions`)
<img src="docs/screenshots/book-requests.png" alt="Book Requests dashboard with KPI counters, status tabs, quota badge, + Request a Book CTA, and request cards with peer upvote buttons" width="100%" />

> **What you are seeing:** The **Book Requests & Requisitions** console displays live KPI counters (**Total Requests**, **Pending Review**, **In Procurement**, **Available Now**), status filter tabs, a fair student quota pill (`0 / 5 Pending Requests`), and a **`+ Request a Book`** CTA. Each request card surfaces its approval stage, requester role (`FACULTY` / `STUDENT`), requested format (`Physical Copy` / `Online`), course code (`CS-102`, `CS-101`), and a **`+1` peer upvote** counter to help librarians prioritize acquisitions.

---

### 9. Contactless QR Library Pass & Attendance (`/attendance`)
<img src="docs/screenshots/library-pass-attendance.png" alt="Library Pass page showing daily visitor metrics, scannable NEMSU Digital QR Pass, visit purpose selector, Institutional ID Number, and Download/Print buttons" width="100%" />

> **What you are seeing:** The **Library Pass** view gives students and faculty a personal contactless doorway credential under RA 10173 privacy rules (staff roles additionally access the live camera/barcode gate scanner). Members can choose their visit purpose (`Study / Review`, research, borrowing), present their scannable **NEMSU Tandag Campus Digital QR Pass** linked to their Institutional ID (`23-00127`), download a PNG or print their pass, and inspect today's attendance activity and visit history.

---

### 10. Member Profile & Official Institutional Smart Pass (`/profile`)
<img src="docs/screenshots/profile-smart-pass.png" alt="Member Profile page with NEMSU institutional cover banner, avatar, student badges, My Library summary cards, and dark Official Institutional Smart Pass with Inspect ID" width="100%" />

> **What you are seeing:** Each member's **Profile** features the default **NEMSU institutional cover banner**, customizable circular avatar (with Cropper.js adjust studio and mobile long-press controls), institutional credentials (`Student ID Number: 23-00127`, `BSCS · 4th Year`), quick **My Library** cards (**Continue reading**, **Book requests**, **My loans**), and the **Official Institutional Smart Pass** card with a live QR code and the **`Inspect ID`** button (which opens the 5-layer anti-extraction Solid-3D 360° Physical ID viewer).

---

### 11. Secure Sign-In Gate (`/login`)
<img src="docs/screenshots/sign-in.png" alt="Libre-Library Sign-In page accepting Institutional ID, Username, or Email with password visibility toggle" width="100%" />

> **What you are seeing:** The clean, distraction-free **Sign-In Gate** authenticates students, faculty, librarians, and administrators using their **Institutional ID (`YY-NNNNN`)**, username, or email backed by Bcrypt password hashing, rate limiting, and stdlib HMAC-SHA256 sessions with instant server-side redirects back to the requested page.

---

## Core Modules & Routes

All 19 NiceGUI pages are registered in [`main.py`](main.py) behind `require_page_auth()` (except `/login` and `/signup`), alongside 20 FastAPI endpoints.

### 1. Catalog, Universal Reader & Annotations
* **Routes**: [`/`](ui/pages/home.py), [`/books`](ui/pages/book_collection.py), [`/book/{book_id}`](ui/pages/book_details.py), [`/read/{book_id}`](ui/pages/reader_interface.py), [`/api/progress`](core/external_api/progress_router.py), [`/api/annotations`](core/external_api/annotations_router.py)
* **Capabilities**: MongoDB-paginated catalog with segmented status tabs (All, Reading, Completed, Favorites), fluid responsive cover grids with `?v=<mtime>` caching, locally bundled **PDF.js** & **EPUB.js** in-browser viewers, structured DOCX/PPTX/TXT/MD readers, thumb-zone progress scrubber, tap-to-jump bottom sheet with jump-back undo pill & mobile keyboard-resize guard, Contents/Outline drawer, universal single-column centered EPUB covers, debounced page/CFI progress sync, 4-color pastel highlights, sticky notes drawer (`H`), rate-limited in-reader TARS concept explainer, and 1-click Markdown study guide export.

### 2. TARS Local AI Librarian & Hybrid RAG
* **Route**: [`/chat`](ui/pages/chat.py) · **Engine**: [`core/ai_engine/rag_pipeline.py`](core/ai_engine/rag_pipeline.py), [`core/ai_engine/llm_engine.py`](core/ai_engine/llm_engine.py)
* **Capabilities**: Runs 100% locally via `llama-cpp-python` (`qwen2.5-3b-instruct-q4_k_m.gguf`) or local **Gemma 4 E4B** (`scripts/start_gemma4.ps1`) off the UI event loop with serialized model access and optional remote provider failover. Combines ChromaDB dense retrieval (`all-MiniLM-L6-v2` with INT8 AVX2 ONNX acceleration), atomic JSON-cached BM25 lexical search, CrossEncoder reranking, and catalog-card indexing.
* **Citation Deep-Linking & Syllabus Scoping**: Converts `[Book: ... | Page N]` tags into clickable links (`/read/{book_id}?page=N&highlight=...`) with `.citation-pulse` text highlighting without overwriting saved bookmarks; supports course-syllabus scoped retrieval synced with approved FM-LIBS-002 holdings.

### 3. Extract-First Document Summarizer & Offline OCR
* **Route**: [`/summarizer`](ui/pages/summarizer.py) · **Engine**: [`core/services/summarizer_service.py`](core/services/summarizer_service.py), [`core/services/extractive_summarizer.py`](core/services/extractive_summarizer.py)
* **Capabilities**: **Extract-first, LLM-second** pipeline using cached document extraction plus offline **RapidOCR** (`rapidocr-onnxruntime`) for scanned PDFs and uploaded images. Produces immediate deterministic **TF-IDF + MMR** summaries with clickable `[p. N]` citations across 4 modes (*Executive Overview*, *Exhaustive Study Guide*, *Key Concepts & Definitions*, *Q&A Active Recall Prep*) and 3 lengths (`short`, `standard`, `deep`), chapter outlines, a 48-entry LRU cache, and optional grounded TARS AI polish.

### 4. Topic-First Study Planner, Offline Practice Quizzes & 3D Flashcards
* **Routes**: [`/planner`](ui/pages/planner.py), `/planner/multiple-choice`, `/planner/flashcards` · **Services**: [`core/services/quiz_generation.py`](core/services/quiz_generation.py), [`core/services/quiz_attempt.py`](core/services/quiz_attempt.py), [`core/services/flashcard_extraction.py`](core/services/flashcard_extraction.py)
* **Capabilities**: Unified topic-first hub with a single **`+ New Topic`** modal (supporting empty topics or immediate Library/Upload document attachment), compact 3-row mobile-first topic cards with state-aware side-by-side actions (`+ Q&A` / `Q&A` and `+ Flashcards` / `Flashcards`), and dedicated topic-bound study pages for **Multiple Choice Q&A** (1–30 deterministic offline questions with same-lesson distractors, per-attempt choice shuffling, server-side grading, source-backed excerpts, and missed-question retry) and **3D Flashcards** (offline definition & fill-in-the-blank synthesis, keyboard navigation, and direct cross-mode handoff).

### 5. Student Book Requests & Faculty Curriculum Requisitions
* **Route**: [`/requisitions`](ui/pages/requisitions.py) · **Repository**: [`core/database/repositories/requisition_repository.py`](core/database/repositories/requisition_repository.py)
* **Capabilities**:
  * **Students**: Submit requests for `Online / Digital`, `Physical Copy`, or `Either`, upvote peer requests (`+1`), receive automatic duplicate detection, self-withdraw pending items, and stay within a fair `5`-pending-request quota (`STUDENT_PENDING_LIMIT = 5`).
  * **Faculty & Staff**: Syllabus textbook requests with live budget calculation (`Unit Price × Copies`), 5-stage procurement stepper (`Pending Review` → `Approved` → `In Procurement` → `Available in Library` / `Declined`), catalog fulfillment linking, and formula-sanitized **FM-LIBS-002** CSV export.

### 6. Contactless QR Attendance Gate & Privacy Shield
* **Route**: [`/attendance`](ui/pages/attendance.py) · **Components**: [`components/attendance/`](components/attendance/)
* **Capabilities**: Sub-200ms camera QR (locally bundled `html5-qrcode`) and USB/Bluetooth barcode scanner, 1-tap purpose embedding on digital passes (`|PURPOSE:<val>`), PHT calendar-day midnight auto-expiry (`Expired (No Checkout)`), symmetrical 15-second anti-bounce cooldown, per-identifier `asyncio.Lock` deduplication, departure overdue-loan alerts, and **FM-LIBS-009** CSV export. Under RA 10173, the gate terminal and visitor ledgers are strictly restricted to `librarian` and `admin`; students and faculty see only their personal digital QR pass.

### 7. Profile Studio, Solid-3D Physical ID Inspector & Activity Telemetry
* **Routes**: [`/profile`](ui/pages/profile.py), `/profile/{user_id}` · **Components**: [`components/profile/`](components/profile/) · **Services**: [`core/services/user_telemetry.py`](core/services/user_telemetry.py), [`core/services/telemetry_store.py`](core/services/telemetry_store.py)
* **Profile & Media Studio**: Automatic **NEMSU institutional default cover banner** (`static/default_nemsu_cover.jpg`) for new accounts, lazy-loaded Cropper.js 1:1 avatar and 3.1:1 cover editor (JPEG/PNG/WebP up to 20 MiB), handheld long-press photo controls (`components/profile/photo.py`) with tap-to-preview lightbox, read-only shareable visitor profile (`/profile/{user_id}`), and zero-reload navbar avatar sync.
* **Inspect ID (Solid-3D Clockwise 360° Flip)**: Accessible on Profile, Admin Console, and Librarian Desk. Renders an 8px-extruded laminated 3D PVC card using GPU compositor-thread WAAPI animation (`0° → 180° → 360° → …` continuous clockwise rotation at 60/120fps on desktop & handhelds) with DPR-matched HD rendering and a **5-layer anti-extraction shield** (detailed under [Security](#security-privacy--data-durability)).
* **Durable Activity Telemetry & Heatmap**: 53-week × 7-day CSS Grid contribution heatmap with zero-JS CSS tooltips, streak/habit analytics, and 1-click **JSON Activity History Export** (`libre_library_activity_<year>.json`).

### 8. Operations, Analytics, Accessibility & Admin Governance
* **Routes**: [`/upload`](ui/pages/upload.py), [`/librarian`](ui/pages/librarian.py), [`/analytics`](ui/pages/analytics.py), [`/admin`](ui/pages/admin.py)
* **Capabilities**: Hardened multi-format ingestion (magic-byte check, 100 MB limit, PyMuPDF cover generation, retryable non-blocking background RAG indexer), Librarian circulation desk & OPDS 1.2 syndication panel, CHED/AACCUP departmental utilization heatmaps & hourly doorway charts, Admin RBAC/user management & vector maintenance, and the unified **Account & Accessibility Center** ([`components/account_center_dialog.py`](components/account_center_dialog.py)) featuring Light/Dark mode toggle, text scaling, reduced motion, keyboard shortcuts (`?`), password management, and session controls.

---

## RBAC & Circulation Policy

Permissions and loan limits are centrally enforced in [`core/security/rbac_policy.py`](core/security/rbac_policy.py) across 19 granular `Permission` flags:

| Role | Display Title | Max Active Loans | Loan Duration | Renewal Extension | Max Renewals | Staff / Gate Scanner | Admin Governance |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `student` | Student | **3** | **7 days** | +7 days | 1 | No | No |
| `faculty` | Faculty Member | **10** | **30 days** | +15 days | 2 | No | No |
| `librarian` | University Librarian | **25** | **30 days** | +15 days | 99 | Yes | No |
| `admin` | System Administrator | **50** | **30 days** | +30 days | 99 | Yes | Yes |

* Public `/signup` creates **`student`** accounts only; elevated roles (`faculty`, `librarian`, `admin`) are provisioned from `/admin` or [`tools/bootstrap_admin.py`](tools/bootstrap_admin.py).
* **Last-Active-Admin Protection**: `UserRepository` blocks demoting, deactivating, or deleting the final remaining active `admin` account.

---

## 4-Tier Architecture

```mermaid
graph TD
    subgraph T1["Tier 1: Presentation Layer (NiceGUI 3.4+ / Vue 3 / Quasar / Tailwind / Responsive Touch)"]
        P_Core["Home (/) · Catalog (/books) · Book Details (/book/{id}) · Universal Reader (/read/{id})"]
        P_Study["TARS AI (/chat) · Extract-First Summarizer (/summarizer) · Study Planner (/planner/*)"]
        P_Ops["QR Attendance (/attendance) · Book Requests (/requisitions) · Profile & 3D ID (/profile)"]
        P_Staff["Ingestion Hub (/upload) · Librarian Desk (/librarian) · Analytics (/analytics) · Admin (/admin)"]
    end

    subgraph T2["Tier 2: Security, Routing & Cognitive Engine"]
        Sec["SecurityHeadersMiddleware · Instant SSR Auth Gate · HMAC-SHA256 JWT · RBAC Policy · Rate Limiters"]
        AI_RAG["Hybrid RAG (ChromaDB + Atomic JSON BM25 + CrossEncoder/ONNX + Qwen 2.5 / Gemma 4)"]
        AI_Extract["Extract-First Summarizer (TF-IDF + MMR + RapidOCR) & Offline Quiz/Flashcard Engine"]
        ExtAPI["FastAPI Routers: /api/progress · /api/annotations · /opds · /protected_ids · /healthz"]
    end

    subgraph T3["Tier 3: Domain Services & 13 Repositories"]
        Services["14 Services (PEP 562 Lazy Exports): Ingestion · Chat · Summarizer · Planner/Quizzes · Telemetry · Background Indexer"]
        Repos["13 MongoDB Repositories: Books · Users · Attendance · Circulation · Requisitions · Annotations · Progress · Chat · Planner · Syllabus · Operations · Telemetry"]
    end

    subgraph T4["Tier 4: Persistence & Protected Storage"]
        Mongo[("MongoDB 7.0 (Motor Async) + user_activity_history Mirror")]
        SQLite[("SQLite3 WAL (Append-Only Telemetry + Triggers + 14-Day Rolling Backups)")]
        Vector[("ChromaDB Persistent Vector Store")]
        Vault[("Local Vault: data/books · data/user_ids (Private) · static/")]
    end

    T1 --> Sec
    Sec --> Services
    Sec --> ExtAPI
    Services --> AI_RAG
    Services --> AI_Extract
    Services --> Repos
    ExtAPI --> Repos
    AI_RAG <--> Vector
    Repos <--> Mongo
    Services <--> SQLite
    Services <--> Vault
```

---

## Security, Privacy & Data Durability

| Area | Implemented Control |
| :--- | :--- |
| **Authentication & Sessions** | Zero-dependency stdlib HMAC-SHA256 JWT (`core/auth/jwt_handler.py`, 30-min idle / 12-hr absolute expiry), Bcrypt password hashing, instant SSR auth gating (`require_page_auth()`) with HTTP 303 redirect, 15s bounded session account cache invalidated on all account mutations, and rate limiting (`core/auth/rate_limit.py`) on login, OPDS, and `/api/annotations/explain`. |
| **5-Layer Physical ID Shield** | (1) Private gitignored `data/user_ids/` storage behind `/protected_ids/{target_user_id}/{side}` enforcing session auth, owner/staff RBAC, `Sec-Fetch-Site != cross-site`, and `Sec-Fetch-Dest != document`; (2) 90-second viewer-bound HMAC tokens; (3) `no-store` fetch painted onto `<canvas>` with immediate `URL.revokeObjectURL` (no `<img src>`); (4) dynamic forensic pixel watermark (viewer + timestamp); (5) interaction shield blocking right-click, long-press, drag-out, and `@media print`. |
| **Input & Export Safety** | Binary magic-byte validation on PDF/Office/image uploads (`core/utils/media_handler.py`, `ingestion_service.py`), path traversal confinement & `safe_js_string` JS/XSS escaping (`core/utils/security_utils.py`), CSV formula injection neutralization (`sanitize_csv_cell`) on FM-LIBS-002 & FM-LIBS-009 exports, atomic JSON BM25 cache (replacing unsafe `pickle`), and `SecurityHeadersMiddleware` (`nosniff`, `SAMEORIGIN`, `CSP-Report-Only`, conditional `HSTS`). |
| **Multi-Tenant & IDOR Guards** | Ownership enforcement on `ChatRepository.delete_chat_session()`, `CirculationRepository.renew_loan()` (blocking overdue renewal bypass), bounded borrower locks, role whitelist & cascade cleanup on user deletion, and `VALID_STATUSES` guard on requisitions. |
| **Append-Only Telemetry & Backups** | WAL-mode SQLite (`core/services/telemetry_store.py`) with `BEFORE DELETE` and monotonic `BEFORE UPDATE` triggers, `account_key` stability across UUID rotation, rolling 14-day SQLite backups (`data/backups/telemetry/`), permanent MongoDB `user_activity_history` mirror (`$max`/`$addToSet`) with auto-heal, full staged-swap `tools/backup.py` disaster recovery, and 1-click JSON export. |

---

## ISO/IEC 25010 & Academic SRS Alignment

### ISO/IEC 25010 Product Quality Characteristics

| Characteristic | System Implementation & Evidence |
| :--- | :--- |
| **Functional Suitability** | Full 4-role coverage across digital archive, universal offline reader/annotations, local RAG + syllabus scoping, offline summarizer/OCR, topic-first study planner with offline quizzes/flashcards, QR attendance, book requests/requisitions, analytics, and physical ID inspection. |
| **Performance Efficiency** | Instant SSR page rendering, 5-minute mobile reconnect window (Engine.IO 60s ping timeout), 24h private `?v=<mtime>` book cover caching, 15s session account cache, lazy Cropper loading, `libre-static-v2` SW caching of `/_nicegui/` framework bundles (~1.3 MB saved per repeat visit), ~3.1s cold boot via PEP 562 lazy services, `GZipMiddleware`, and 60/120fps WAAPI animations. |
| **Compatibility** | 100% local-first with zero required external CDN/API dependencies (verified with all external requests blocked in `offline_readers_browser.py`); responsive desktop & handheld layouts verified across 12 viewports (`handheld_phase1_browser.py`); standard PDF/EPUB/DOCX/PPTX/CSV/JSON/OPDS 1.2 support. |
| **Usability & Accessibility** | Light & Dark theme contrast enforcement (`test_design_system_and_a11y.py`), `≥ 44px` touch targets, mobile bottom-sheet modals & thumb-zone reader scrubber, keyboard shortcuts (`?`, `/`, `H`, `G`, `C`, `Home`/`End`, Arrows), `prefers-reduced-motion` support, and Account & Accessibility Center. |
| **Reliability** | Append-only SQLite + MongoDB telemetry mirror & auto-heal, `/healthz` MongoDB liveness probe, last-active-admin protection, retryable background RAG indexing, staged backup/restore utility, and per-identifier attendance locks. |
| **Security** | RBAC policy matrix, HMAC-SHA256 sessions, rate limiting, 5-layer Physical ID anti-extraction shield, RA 10173 attendance privacy gating, magic-byte validation, CSV/XSS sanitization, and closed IDORs (`test_system_hardening.py`). |
| **Maintainability** | Clean 4-tier separation (17 UI page modules, 14 services, 13 repositories), automated CI matrix (Ubuntu + Windows, Python 3.11/3.12), `ruff` static analysis, `pyright core` type checking, and 57 unit test modules + 12 Playwright browser check scripts/fixtures. |
| **Portability** | Self-contained Python `.venv` + Windows one-click `start_app.bat` (`--local` / `--no-ngrok`) and multi-stage non-root `Dockerfile` + `docker-compose.yml`. |

### Academic SRS Traceability (CS 413 — NEMSU Tandag Campus)

| SRS Objective | Implemented Modules |
| :--- | :--- |
| **S.O. 1 — Multi-Format Archive** | `/upload`, `/books`, `/read/{book_id}`, `/api/progress`, `/api/annotations`, `/opds` |
| **S.O. 2 — Private Local AI Research** | `/chat`, `/summarizer`, `/planner`, `/planner/multiple-choice`, `/planner/flashcards` |
| **S.O. 3 — Doorway Traffic Automation** | `/attendance` (QR/barcode gate, FM-LIBS-009, RA 10173 staff-only RBAC) |
| **S.O. 4 — Curricular Acquisition** | `/requisitions` (Student Book Requests + Faculty FM-LIBS-002 Requisitions) |
| **S.O. 5 — Institutional Analytics** | `/analytics` (program heatmaps, hourly traffic, CHED/AACCUP narratives), `/profile` telemetry |
| **S.O. 6 — Governance & Verification** | `/admin`, `/librarian`, `core/security/rbac_policy.py`, `tests/`, `browser_checks/`, CI |

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Web UI & API** | [NiceGUI 3.4+](https://nicegui.io/) (FastAPI + Uvicorn + Vue 3 + Quasar) · Tailwind CSS · Light/Dark Theme · PWA Service Worker |
| **Primary Database** | [MongoDB 7.0](https://www.mongodb.com/) via `motor` / `pymongo` · Pydantic v2 (`pydantic-settings`) |
| **Telemetry Store** | SQLite3 (WAL mode, append-only triggers, rolling backups) + MongoDB `user_activity_history` mirror |
| **Main Local AI** | **Qwen 2.5 3B** (`llama-cpp-python` GGUF) & **Gemma 4 E4B** (`llama.cpp` CUDA/GGUF server via `scripts/start_gemma4.ps1`) |
| **RAG & Offline OCR** | ChromaDB · `sentence-transformers` (`all-MiniLM-L6-v2` ONNX INT8) · `rank-bm25` · CrossEncoder · `rapidocr-onnxruntime` |
| **Document Engines** | PyMuPDF (`fitz`) · Bundled PDF.js 3.11 · Bundled EPUB.js + JSZip · `pypdf` · `python-docx` · `python-pptx` · `EbookLib` |
| **Auth & Media** | Stdlib HMAC-SHA256 JWT · `bcrypt` · `cryptography` · Pillow · Lazy Cropper.js · `qrcode` · Bundled `html5-qrcode` |
| **Deployment & QA** | Docker & Docker Compose · GitHub Actions · `unittest` · Playwright · `ruff` · `pyright` · `pip-audit` |

---

## Repository Structure

```plaintext
Libre-Library/
├── .github/workflows/ci.yml       # Matrix CI (Ubuntu/Windows, Py 3.11/3.12), Playwright, Ruff, Pyright, pip-audit
├── Dockerfile                     # Multi-stage non-root python:3.11-slim image with /healthz check
├── docker-compose.yml             # MongoDB 7.0 + Libre-Library orchestration
├── main.py                        # NiceGUI entrypoint, 19 page routes, /protected_ids, /static_books, /healthz
├── app_startup.py                 # Background RAG indexer & startup lifecycle orchestrator
├── start_app.bat                  # Parallel Windows launcher (app + optional Ngrok tunnel; --local / --no-ngrok)
├── download_model.py              # Offline SentenceTransformers embedding pre-downloader
├── requirements.txt               # Full runtime dependencies
├── requirements-ci.txt            # Lightweight CI dependencies (+ ruff, pyright)
├── docs/                          # Documentation, audit reports, and README screenshots
│   └── screenshots/               # 11 live application preview screenshots embedded in README.md
├── components/                    # Reusable UI modules
│   ├── attendance/                # scanner.py, qr_pass.py, log_table.py
│   ├── book_details/              # dialogs.py, reading_card.py, specs_grid.py
│   ├── chat/                      # dialogs.py, history_drawer.py, input_bar.py, message_bubble.py
│   ├── profile/                   # id_card.py, media_modals.py, photo.py, physical_id_modal.py, stats_badges.py
│   └── *.py                       # header, sidebar, account_center_dialog, book_card, catalog_status_tabs,
│                                  # flashcard_carousel, practice_quiz*, pull_to_refresh, study_*, summarizer_panel
├── core/
│   ├── ai_engine/                 # fast_chunker.py, llm_engine.py, rag_pipeline.py
│   ├── auth/                      # entry_gate.py, jwt_handler.py (stdlib HMAC-SHA256), rate_limit.py
│   ├── database/                  # models.py, mongo_manager.py, migrations.py
│   │   └── repositories/          # 13 domain repos + base_repository.py
│   ├── external_api/              # annotations_router.py, opds_router.py, progress_router.py
│   ├── security/                  # rbac_policy.py (4 roles, 19 permissions, loan quotas)
│   ├── services/                  # 14 domain services (PEP 562 lazy __init__.py)
│   └── utils/                     # assets.py, cover_manager.py, media_handler.py, metadata_scraper.py,
│                                  # security_utils.py, text_extractor.py
├── ui/
│   ├── components/                # role_navigation.py
│   ├── pages/                     # 17 route page modules (home, books, reader, chat, summarizer, planner*,
│   │                              # attendance, requisitions, profile, analytics, librarian, admin, upload, auth)
│   └── theme.py                   # Light/Dark design tokens & typography
├── static/                        # Offline assets: default_nemsu_cover.jpg, sw.js (libre-static-v2), css/ (app.css,
│                                  # reader_nav.css), js/ (reader_nav.js, cropper), vendor/ (pdfjs, epubjs, qrcode),
│                                  # pdf-viewer/, epub-viewer/
├── tools/                         # Active CLI utilities: bootstrap_admin, backup, reindex_catalog, eval_rag,
│                                  # audit_storage, manage_users, reset_dev_data, verify_system (+ archive/)
├── tests/                         # 57 automated unit test modules
├── browser_checks/                # 12 Playwright E2E/handheld/offline browser checks & fixtures
└── data/                          # Git-ignored runtime vault (books/, user_ids/, backups/, SQLite telemetry)
```

---

## Getting Started

### Option A: Local Setup (Windows / Linux / macOS)

#### 1. Prerequisites
* **Python** `3.11` or `3.12`
* **MongoDB Community Server** running on `mongodb://localhost:27017`
* *(Optional)* **NVIDIA GPU with CUDA** for accelerated local Qwen 2.5 3B / Gemma 4 E4B inference, and **Ngrok** for remote/mobile access via `start_app.bat`

#### 2. Install & Initialize

```powershell
# 1. Clone and enter the repository
git clone https://github.com/K1ezy/Kieser-s-Libre-Library.git
cd Kieser-s-Libre-Library

# 2. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies & pre-download offline embeddings
pip install -r requirements.txt
python download_model.py

# 4. Ensure MongoDB is running, then bootstrap your first administrator account
net start MongoDB
python tools/bootstrap_admin.py
```

#### 3. Launch

```powershell
# Windows one-click launcher (starts Libre-Library + Ngrok tunnel in parallel):
.\start_app.bat

# Local-only mode (skip Ngrok tunnel):
.\start_app.bat --local

# Or run directly on any OS:
python main.py
```

Open **`http://localhost:8080`** (liveness check: `http://localhost:8080/healthz`).

For local Gemma 4 E4B chat on Windows, put Google's [text-only QAT Q4_0 GGUF](https://huggingface.co/google/gemma-4-E4B-it-qat-q4_0-gguf/blob/main/gemma-4-E4B_q4_0-it.gguf)
in `models/Gemma4-Libre-Library` inside the checkout. Place the extracted
llama.cpp CUDA build in its `runtime` subdirectory. Set `GEMMA4_HOME` in Windows
if you use another install directory.
Add these lines to `.env` and use `start_app.bat --local`:

```dotenv
AI_PROVIDER=openai
OPENAI_API_BASE=http://127.0.0.1:8091/v1
OPENAI_API_KEY=
OPENAI_MODEL=libre-gemma4-e4b
AI_WARMUP_ON_STARTUP=true
```

The launcher starts the model on loopback with an 8,192-token context and one
inference slot, then reuses it on subsequent launches.
Retrieval models warm up in the background when Libre-Library starts. For faster
decoding, place the [matching QAT draft GGUF](https://huggingface.co/ensky0/gemma-4-E4B-it-qat-q4_0-gguf-assistant)
beside the main weights. The launcher falls back to the main model if the draft
model fails to start.
If you run `python main.py` directly, run `powershell -File scripts/start_gemma4.ps1`
first. Saved MongoDB provider settings take precedence over `.env`.

> **Session Entry & LAN Sharing Notes**
> * Authenticated sessions persist smoothly across page reloads within the 30-minute idle and 12-hour absolute timeout window and render immediately via SSR; unauthenticated requests receive an instant HTTP 303 redirect to `/login?next=<path>` and return to the requested page after sign-in.
> * For local-network sharing (e.g., classroom or survey evaluation), other devices connect to `http://<HOST_IPV4>:8080` with `RELOAD=false`. `AUTO_INDEX_ON_STARTUP` and `AI_WARMUP_ON_STARTUP` default to `false` to conserve resources on shared servers. Trigger vector re-indexing from **Admin → Vector Maintenance** or `python tools/reindex_catalog.py`.

---

### Option B: Docker Compose Deployment

Create a `.env` file in the project root with your MongoDB credentials:

```env
MONGO_ROOT_USER=libre_admin
MONGO_ROOT_PASSWORD=change_this_strong_password
CORS_ALLOWED_ORIGINS=http://localhost:8080
```

Then build and start both containers (`mongo:7.0` + `libre-library`):

```bash
docker compose up -d --build
docker compose logs -f libre-library
```

* Web UI: `http://localhost:8080` · Health check: `http://localhost:8080/healthz`
* MongoDB persists in the `mongo_data` volume; documents, vectors, models, and uploads persist in `./data`, `./chroma_db`, `./models`, and `./static/uploads`.

---

## Testing, Browser Checks & CI

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs a cross-platform matrix (`ubuntu-latest` & `windows-latest`, Python `3.11` & `3.12`) covering unit tests, static analysis, type checks, Playwright browser verification, security linting, and dependency audits:

```powershell
# 1. Unit tests (57 test modules)
python -m unittest discover -s tests -p "test_*.py" -v

# 2. Targeted security, mobile perf, reader nav, planner, Physical ID & a11y checks
python -m unittest tests/test_system_hardening.py tests/test_mobile_perf_and_caching.py tests/test_reader_navigation.py tests/test_planner_refactor.py tests/test_physical_id.py tests/test_telemetry_durability.py tests/test_book_requests.py tests/test_summarizer_upgrade.py tests/test_design_system_and_a11y.py

# 3. Static linting, type checking & syntax compilation (matches CI)
ruff check . --select=E9,F,B
pyright core
python -m compileall -q .

# 4. Playwright browser checks (set LIBRE_BROWSER_CHANNEL=msedge on Windows if using Edge)
python -m browser_checks.auth_entry_browser
python -m browser_checks.profile_activity_browser
python -m browser_checks.handheld_phase1_browser
python -m browser_checks.practice_quiz_browser
python -m browser_checks.offline_readers_browser
python -m browser_checks.reader_navigation_browser
```

---

## OPDS 1.2 E-Reader Feed

Libre-Library serves an authenticated **OPDS 1.2 (Atom XML)** catalog for wireless e-reader browsing and downloads:

* **Root Catalog**: `http://<host>:8080/opds` (or `/opds/v1.2/catalog.xml`)
* **Feeds**: `/opds/v1.2/all.xml` · `/opds/v1.2/new.xml` · `/opds/v1.2/search.xml`
* **Compatible Clients**: KOReader, Moon+ Reader, Apple Books, and other OPDS 1.2 compliant e-ink/mobile readers (HTTP Basic or Bearer auth, rate-limited).

---

## Academic Credits & License

* **Institution:** North Eastern Mindanao State University (NEMSU) — Tandag Campus
* **Program & Course:** Bachelor of Science in Computer Science (BSCS-4C) · CS 413 — Software Engineering 2
* **Research Team:** Emmanuel Amista · Kieser Loren · Kenneth Pañares · Josepito Quezada
* **Project Adviser:** Dr. Cherly B. Sardovia
* **License:** **MIT License** — free for personal, academic, and non-commercial institutional use.
