"""Modular dialogs for Student Book Requests, Faculty FM-LIBS-002 Requisitions, and Staff Review."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict
from nicegui import ui

from core.database.mongo_manager import mongo_db

DEPARTMENTS = ["BSCS", "BSIT", "BSED", "BEED", "BSBA", "BSHM", "Crim", "Nursing", "GENERAL"]
URGENCY_LEVELS = ["Normal", "Urgent", "Critical Priority"]
FORMAT_OPTIONS = ["Online / Digital", "Physical Copy", "Either"]
REVIEW_STATUSES = [
    "Pending Review",
    "Approved",
    "In Procurement",
    "Available in Library",
    "Declined",
]


def open_book_request_dialog(
    *,
    user_id: str,
    user_name: str,
    user_email: str,
    user_role: str,
    user_department: str,
    on_submitted: Callable[[], Awaitable[None]],
    prefill_title: str = "",
) -> None:
    """Opens a role-adaptive Book Request / FM-LIBS-002 dialog with live duplicate detection."""
    is_student = user_role == "student"

    with ui.dialog().props('aria-modal="true"') as req_dialog:
        with ui.card().classes(
            'libre-dialog-form w-full max-w-xl p-0 overflow-hidden rounded-t-3xl sm:rounded-3xl '
            'bg-white border border-slate-200 shadow-2xl flex flex-col max-h-[88dvh]'
        ).props('data-testid="book-request-dialog"'):
            # Header
            with ui.row().classes('w-full justify-between items-center p-4 sm:p-5 pb-3 border-b border-slate-100 shrink-0'):
                with ui.row().classes('items-center gap-2 min-w-0'):
                    ui.icon('post_add', size='md').classes('text-indigo-600 shrink-0')
                    ui.label('Request a Book' if is_student else 'Book Requisition Form').classes(
                        'text-base sm:text-xl font-black text-slate-900 truncate'
                    )
                    if not is_student:
                        ui.label('FM-LIBS-002').classes(
                            'text-xs font-bold bg-indigo-50 text-indigo-700 px-2 py-0.5 rounded border border-indigo-200 shrink-0'
                        )
                ui.button(icon='close', on_click=req_dialog.close).props(
                    'flat round dense color=grey-7 aria-label="Close request dialog"'
                ).classes('min-w-[44px] min-h-[44px] shrink-0')

            # Body
            with ui.column().classes('w-full p-4 sm:p-5 overflow-y-auto flex-1 gap-2'):
                ui.label(
                    'Request an online e-book or physical copy for the library. We will check if it is already available or requested.'
                    if is_student
                    else 'Submit textbook titles or reference materials to the library collection committee (Form FM-LIBS-002).'
                ).classes('text-xs text-slate-600 mb-1')

                b_title = ui.input(
                    label='Book / Resource Title *',
                    value=prefill_title,
                    placeholder="e.g., Clean Architecture or Introduction to Algorithms",
                ).classes('w-full').props('rounded outlined dense stack-label autofocus')

                # Live duplicate warning container
                dup_box = ui.column().classes('w-full gap-1.5')

                async def check_duplicates():
                    dup_box.clear()
                    val = (b_title.value or "").strip()
                    if len(val) < 3:
                        return
                    matches = await mongo_db.find_requisition_duplicates(val, limit=3)
                    cat_hits = matches.get("catalog_matches") or []
                    req_hits = matches.get("request_matches") or []
                    if not cat_hits and not req_hits:
                        return
                    with dup_box:
                        with ui.column().classes(
                            'w-full p-3 rounded-xl bg-amber-50 border border-amber-200 gap-2'
                        ):
                            ui.label('Similar title(s) found — avoid duplicates:').classes(
                                'text-xs font-bold text-amber-800'
                            )
                            for c in cat_hits:
                                cid = c.get('id')
                                with ui.row().classes('w-full items-center justify-between gap-2 flex-wrap'):
                                    ui.label(
                                        f"In Catalog: {c.get('title', 'Untitled')} ({c.get('file_type', 'DOC')})"
                                    ).classes('text-xs font-semibold text-slate-800 flex-1 min-w-0 truncate')
                                    if cid:
                                        ui.button(
                                            'Open Book',
                                            on_click=lambda target=cid: (req_dialog.close(), ui.navigate.to(f'/book/{target}')),
                                        ).props('flat dense no-caps size=xs color=indigo').classes('font-bold shrink-0')
                            for r in req_hits:
                                rid = r.get('id')
                                votes = int(r.get('upvote_count', 1) or 1)
                                with ui.row().classes('w-full items-center justify-between gap-2 flex-wrap'):
                                    ui.label(
                                        f"Already Requested: {r.get('book_title', '')} · {r.get('status', 'Pending')} ({votes} vote{'s' if votes != 1 else ''})"
                                    ).classes('text-xs font-semibold text-slate-800 flex-1 min-w-0 truncate')

                                    async def upvote_existing(target_id=rid):
                                        res = await mongo_db.toggle_requisition_upvote(target_id, user_id)
                                        if res.get('success'):
                                            ui.notify('Upvoted existing request!', type='positive')
                                            req_dialog.close()
                                            await on_submitted()

                                    ui.button('+1 Upvote', on_click=upvote_existing).props(
                                        'unelevated dense no-caps size=xs color=indigo'
                                    ).classes('font-bold px-2.5 rounded-lg shrink-0')

                b_title.on('blur', check_duplicates)
                if prefill_title and len(prefill_title.strip()) >= 3:
                    ui.timer(0.15, check_duplicates, once=True)

                # Preferred Format (Online vs Physical vs Either)
                ui.label('Preferred Format *').classes('text-xs font-bold text-slate-700 mt-1')
                b_format = ui.toggle(
                    FORMAT_OPTIONS,
                    value='Online / Digital' if is_student else 'Physical Copy',
                ).props('unelevated spread no-caps toggle-color=indigo color=slate-100 text-color=slate-700').classes(
                    'w-full rounded-xl border border-slate-200 mb-1'
                )

                with ui.row().classes('w-full gap-2 flex-wrap sm:flex-nowrap'):
                    b_author = ui.input(label='Author *', placeholder='e.g., Robert C. Martin').classes(
                        'flex-1 min-w-[140px]'
                    ).props('rounded outlined dense stack-label')
                    b_edition = ui.input(label='Edition / ISBN (optional)', placeholder='e.g., 3rd Ed. or ISBN').classes(
                        'w-full sm:w-44'
                    ).props('rounded outlined dense stack-label')

                b_publisher = None
                b_copyright = None
                b_price = None
                b_copies = None
                b_urgency = None

                if is_student:
                    with ui.row().classes('w-full gap-2 flex-wrap sm:flex-nowrap'):
                        b_course_code = ui.input(label='Course code (optional)', placeholder='e.g., CS 301').classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense stack-label')
                        b_dept = ui.select(DEPARTMENTS, value=user_department, label='Department').classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense options-dense')
                    b_course_title = ui.input(label='Course title (optional)', placeholder='e.g., Data Structures').classes(
                        'w-full'
                    ).props('rounded outlined dense stack-label')
                    b_justification = ui.textarea(
                        label='Why would this book help? (optional)',
                        placeholder='Helpful reference for class projects, exam review, or capstone research.',
                    ).classes('w-full').props('rounded outlined dense stack-label rows=2')
                else:
                    with ui.row().classes('w-full gap-2 flex-wrap sm:flex-nowrap'):
                        b_publisher = ui.input(label='Publisher', placeholder='e.g., McGraw-Hill').classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense stack-label')
                        b_copyright = ui.input(label='Copyright Year', placeholder='e.g., 2024').classes(
                            'w-full sm:w-36'
                        ).props('rounded outlined dense stack-label')

                    with ui.row().classes('w-full gap-2 flex-wrap sm:flex-nowrap'):
                        b_course_code = ui.input(label='Course Code *', placeholder='e.g., CS 413').classes(
                            'w-full sm:w-32'
                        ).props('rounded outlined dense stack-label')
                        b_course_title = ui.input(label='Course Title *', placeholder='e.g., Software Engineering 2').classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense stack-label')

                    with ui.row().classes('w-full gap-2 flex-wrap sm:flex-nowrap'):
                        b_price = ui.number(label='Est. Unit Price (PHP)', value=0, min=0).classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense stack-label')
                        b_copies = ui.number(label='Copies Requested *', value=1, min=1).classes(
                            'w-full sm:w-36'
                        ).props('rounded outlined dense stack-label')

                    with ui.row().classes('w-full gap-2 flex-wrap sm:flex-nowrap'):
                        b_dept = ui.select(DEPARTMENTS, value=user_department, label='Department / Program').classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense options-dense')
                        b_urgency = ui.select(URGENCY_LEVELS, value='Normal', label='Urgency Level').classes(
                            'flex-1 min-w-[140px]'
                        ).props('rounded outlined dense options-dense')

                    b_justification = ui.textarea(
                        label='Syllabus Justification / Reason for Acquisition',
                        placeholder='Required for updated syllabus reference and laboratory projects.',
                    ).classes('w-full').props('rounded outlined dense stack-label rows=2')

            # Footer
            with ui.row().classes(
                'libre-dialog-actions w-full justify-end items-center gap-2 p-3 sm:p-4 px-4 sm:px-5 border-t border-slate-100 shrink-0'
            ):
                ui.button('Cancel', on_click=req_dialog.close).props('flat rounded-xl color=grey-7 no-caps').classes(
                    'min-h-[44px] font-bold px-4'
                )

                async def submit_form():
                    title_val = (b_title.value or '').strip()
                    author_val = (b_author.value or '').strip()
                    course_val = (b_course_code.value or '').strip()
                    if not title_val or not author_val:
                        ui.notify('Please enter both Book Title and Author (*)', type='warning')
                        return
                    if not is_student and not course_val:
                        ui.notify('Please enter the Course Code (*)', type='warning')
                        return

                    res = await mongo_db.create_requisition(
                        faculty_id=user_id,
                        faculty_name=user_name,
                        email=user_email,
                        department=b_dept.value or user_department,
                        book_title=title_val,
                        author=author_val,
                        course_code=course_val,
                        course_title=(b_course_title.value or '').strip(),
                        edition_year=(b_edition.value or '').strip(),
                        urgency=(b_urgency.value if b_urgency else 'Normal'),
                        justification=(b_justification.value or '').strip(),
                        publisher=(b_publisher.value if b_publisher else '') or '',
                        copyright_date=(b_copyright.value if b_copyright else '') or '',
                        price=float(b_price.value or 0.0) if b_price else 0.0,
                        copies=int(b_copies.value or 1) if b_copies else 1,
                        requester_role=user_role,
                        requested_format=b_format.value or 'Either',
                    )
                    if res.get('success'):
                        ui.notify(
                            'Book request submitted! Librarians will review it soon.'
                            if is_student
                            else 'Requisition submitted to library committee (FM-LIBS-002)!',
                            type='positive',
                        )
                        req_dialog.close()
                        await on_submitted()
                    else:
                        ui.notify(res.get('error', 'Submission failed'), type='warning')

                ui.button(
                    'Submit Request' if is_student else 'Submit Requisition',
                    icon='send',
                    on_click=submit_form,
                ).props('unelevated rounded-xl color=indigo no-caps data-testid="submit-book-request-btn"').classes(
                    'min-h-[44px] font-bold px-5 shadow-md'
                )

    req_dialog.open()


def open_staff_review_dialog(
    *,
    req_doc: Dict[str, Any],
    reviewer_name: str,
    catalog_books: Dict[str, str],
    on_updated: Callable[[], Awaitable[None]],
) -> None:
    """Librarian/Admin review modal: set status, optional staff note, and optional Catalog Book link."""
    req_id = req_doc.get('id', '')
    cur_status = req_doc.get('status', 'Pending Review')
    cur_note = req_doc.get('admin_notes', '')
    cur_book_id = req_doc.get('catalog_book_id') or None

    with ui.dialog().props('aria-modal="true"') as dlg:
        with ui.card().classes(
            'libre-dialog-confirm w-full max-w-md p-5 rounded-2xl bg-white border border-slate-200 shadow-2xl gap-3'
        ):
            with ui.row().classes('w-full items-center justify-between gap-2 pb-2 border-b border-slate-100'):
                with ui.column().classes('gap-0 min-w-0 flex-1'):
                    ui.label('Update Request Status').classes('text-base font-black text-slate-900')
                    ui.label(req_doc.get('book_title', '')).classes('text-xs text-slate-600 truncate w-full')
                ui.button(icon='close', on_click=dlg.close).props('flat round dense color=grey-7 aria-label="Close"').classes(
                    'min-w-[44px] min-h-[44px]'
                )

            status_sel = ui.select(REVIEW_STATUSES, value=cur_status, label='Workflow Status').props(
                'outlined dense rounded options-dense'
            ).classes('w-full')

            note_inp = ui.textarea(
                label='Staff Note / Reason (shown to requester)',
                value=cur_note,
                placeholder='e.g., Added as EPUB in Catalog, or Out of print — use 8th edition.',
            ).props('outlined dense rounded stack-label rows=2').classes('w-full')

            book_sel = ui.select(
                catalog_books,
                value=cur_book_id if cur_book_id in catalog_books else None,
                label='Link Catalog Book (optional — adds Open Book button)',
                with_input=True,
                clearable=True,
            ).props('outlined dense rounded').classes('w-full')

            with ui.row().classes('w-full justify-end gap-2 pt-2'):
                ui.button('Cancel', on_click=dlg.close).props('flat rounded-xl color=grey-7 no-caps').classes('min-h-[44px] font-bold')

                async def save_review():
                    note_val = (note_inp.value or '').strip() or f'Updated by {reviewer_name}'
                    ok = await mongo_db.update_requisition_status(
                        req_id,
                        status_sel.value,
                        admin_notes=note_val,
                        catalog_book_id=book_sel.value or None,
                    )
                    if ok:
                        ui.notify(f"Marked as '{status_sel.value}'", type='positive')
                        dlg.close()
                        await on_updated()
                    else:
                        ui.notify('Failed to update request status.', type='negative')

                ui.button('Save Update', icon='check', on_click=save_review).props(
                    'unelevated rounded-xl color=indigo no-caps'
                ).classes('min-h-[44px] font-bold px-4')

    dlg.open()
