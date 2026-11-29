# Libre-Library Performance Baseline (PF7)

Recorded: 2026-11-29 (Windows 11, Python 3.11, local MongoDB + ChromaDB + llama.cpp CPU/GPU)

| Subsystem / Metric | Baseline | Notes |
|--------------------|----------|-------|
| Full unit test suite (`unittest discover`) | 244 tests in 100.8 s | Includes ChromaDB + bcrypt + concurrency tests |
| Auth password hashing / verification (bcrypt rounds=12) | ~330 ms CPU | Offloaded to `asyncio.to_thread` (PF1) so event loop stays unblocked (< 2 ms callback) |
| Attendance pass updates | 5,000 ms poll -> < 100 ms push | Replaced 5 s DB polling timer with `AttendanceEventBus` push (PF6) |
| External font requests on offline LAN | 3 external hosts -> 0 | Removed Google Fonts CDN requests (PF4) |
| Static asset cache invalidation | Manual hard refresh -> `?v=<sha256[:8]>` | Content-hash query param via `core.utils.assets.static_url` (PF5) |
| LLM concurrency queueing | Silent wait -> FIFO queue position + cancel | `TarsEngine.stream_response(..., on_queue_update=...)` (PF2) |
| Cover image layout stability | Unsized `<img>` -> explicit `240x360` + `aspect-[2/3]` + WebP thumbs | Prevents CLS on catalog cards (PF3) |
