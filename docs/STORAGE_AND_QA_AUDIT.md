# Storage and quality audit

Audited on 2026-11-10 against the local `libre_library_db` database and `D:\Libre-Library` workspace.

## Where data lives

| Data | Current store |
| --- | --- |
| Accounts, catalog metadata, attendance, reading progress, loans, faculty requests, chat sessions, annotations | MongoDB (`libre_library_db`) |
| Book and cover files | `data/books/<book id>/` |
| User activity summaries and book progress telemetry | `libre_library.db` (SQLite; derived from application activity) |
| Search vectors | Chroma at the configured `CHROMA_PATH` |

The active loan flow uses `book_loans` and the active faculty request flow uses `faculty_requisitions`. `loans`, `requisitions`, and `ui/pages/role_consoles.py` belong to an older, unrouted implementation. Keep those collections and code until a deliberate compatibility and migration review; the collections were empty at this audit.

The live search code writes to Chroma. MongoDB also contains a `vectors` collection used by older bootstrap checks; no active runtime read or write of that collection was found. Verify its consumers and backup requirements before removing it. The empty `planner` collection remains a backward-compatibility fallback for task records in `tasks`.

On 2026-11-10, Chroma held 68,187 chunks. Existing vectors used MongoDB `_id` values for many older books and catalog `id` for newer ones; course-scoped search now checks both. Sixty-three of 104 catalog books had matching Chroma chunks by either ID, leaving 41 without vector coverage. MongoDB indexing flags marked 103 books as pending, so automatic startup indexing would redo much existing work and compete with connected users. Use the Admin re-index action during an off-hours maintenance window to complete or refresh the index, then recheck coverage.

## Repairs made

- Repointed 98 catalog `local_path` values from an old workspace location to verified files in `data/books`. The original documents are backed up in `backups/book_paths_before_repair_20261110T031412Z.json`.
- Quarantined 237 unreferenced test book folders and one unreferenced cover-only folder under `backups/`, each with a manifest.
- Backed up and removed seven reading-progress records whose user or book no longer exists. The backup is `backups/orphan_progress_before_repair_20261110T033022Z.json`.
- Backed up and removed 28 attendance rows left by older integration tests. The backups are `backups/test_attendance_before_cleanup_20261110T033519Z.json` and `backups/legacy_test_attendance_before_cleanup_20261110T033707Z.json`. Test teardown now removes its own rows and avoids deleting accounts that already use fixture identifiers.
- Replaced public book-file serving with an authenticated route and removed invented analytics values. Analytics period controls now query the selected period.
- Connected syllabus mapping to `faculty_requisitions` and canonical catalog book IDs used by chat search.

## Current checks

Run from the repository root:

```powershell
.venv\Scripts\python.exe -m tools.audit_storage
.venv\Scripts\python.exe -m unittest discover -s tests
```

The latest storage audit reports no missing paths among books with `local_path`, no duplicate book/user/progress keys, no orphan reading-progress rows, no unreferenced book folders, and SQLite integrity `ok`.

One catalog entry, *The Chronicles of Narnia: The Complete Collection*, has only a cover and no document. Its Read and Download actions are disabled until library staff restores the file or removes the metadata entry. This audit did not invent or substitute a document.

The administrator account matched a password previously embedded in a repository test. The test no longer contains that credential, but the account password should be rotated by its owner; changing it here could lock out the current administrator.

## Safe maintenance commands

The repair commands print a dry-run summary unless `--apply` is supplied. They back up changed MongoDB documents or move folders to `backups/` before cleanup:

```powershell
.venv\Scripts\python.exe -m tools.repair_book_paths
.venv\Scripts\python.exe -m tools.repair_orphan_progress
.venv\Scripts\python.exe -m tools.quarantine_orphan_test_folders --include-cover-only
```

## Validation limits and next review

The automated suite exercises repositories, routes, and key workflows. A complete click-through of every role-specific button still needs test accounts for student, faculty, librarian, and administrator roles, plus real file and scanner hardware where applicable. Review legacy operations code and collections for removal after verifying that no deployment or external integration uses them. Restore the missing Narnia file or remove its catalog entry after checking the source material.
