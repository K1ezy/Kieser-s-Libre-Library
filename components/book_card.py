from nicegui import ui
from typing import Dict, Any, Optional, Callable
from core.config import settings

def format_author(authors_val: Any) -> str:
    """Safely normalizes author metadata into a clean display string."""
    if not authors_val:
        return "Unknown"
    if isinstance(authors_val, list):
        if not authors_val:
            return "Unknown"
        first = authors_val[0]
        if isinstance(first, dict):
            return first.get('name', 'Unknown')
        return str(first)
    if isinstance(authors_val, str):
        return authors_val.strip()
    return str(authors_val)

def get_format_color(fmt: str) -> tuple:
    """Returns (text_color, bg_color) for format chips."""
    fmt = fmt.upper()
    if fmt == 'PDF':
        return ('text-rose-700', 'bg-rose-50 border-rose-200')
    elif fmt == 'EPUB':
        return ('text-amber-700', 'bg-amber-50 border-amber-200')
    elif fmt == 'DOCX':
        return ('text-sky-700', 'bg-sky-50 border-sky-200')
    elif fmt in ('PPTX', 'PPT'):
        return ('text-indigo-700', 'bg-indigo-50 border-indigo-200')
    return ('text-slate-600', 'bg-slate-100 border-slate-200')

# In-memory cache for disk cover mtimes to avoid synchronous disk stats on every render
_COVER_CACHE: Dict[str, Optional[int]] = {}

def get_disk_cover_url(book_id: str) -> Optional[str]:
    """Return a cache-busted /static_books/<id>/cover.jpg?v=<mtime> URL if cover.jpg exists."""
    if not book_id:
        return None
    if book_id in _COVER_CACHE:
        mtime = _COVER_CACHE[book_id]
        return f"/static_books/{book_id}/cover.jpg?v={mtime}" if mtime is not None else None
    cover_path = settings.BASE_DIR / 'data' / 'books' / book_id / 'cover.jpg'
    try:
        mtime = int(cover_path.stat().st_mtime)
    except OSError:
        mtime = None
    _COVER_CACHE[book_id] = mtime
    return f"/static_books/{book_id}/cover.jpg?v={mtime}" if mtime is not None else None

def has_disk_cover(book_id: str) -> bool:
    return get_disk_cover_url(book_id) is not None

def invalidate_cover_cache(book_id: Optional[str] = None) -> None:
    """Invalidates the in-memory cover existence/mtime cache."""
    if book_id:
        _COVER_CACHE.pop(book_id, None)
    else:
        _COVER_CACHE.clear()

def book_card(
    book: Dict[str, Any],
    action_target: str = 'book',
    on_delete: Optional[Callable[[str, str], Any]] = None
):
    """
    Unified high-performance Book Card component.
    Used across Home Dashboard, Library Collection, and Search results.
    
    Args:
        book: Book dictionary from MongoDB
        action_target: 'book' for book details page, 'read' for direct reader
        on_delete: Optional async/sync callback when delete button is pressed
    """
    book_id = str(book.get('id') or book.get('book_id') or book.get('_id') or '')
    title = book.get('title', 'Untitled')
    author_display = book.get('display_author') or format_author(book.get('authors', []))
    source_campus = book.get('source_campus') or 'Campus not specified'
    
    # Fast In-Memory Cover Detection (0 disk I/O per card)
    disk_cover_url = get_disk_cover_url(book_id)
    if disk_cover_url:
        cover_url = disk_cover_url
    elif book.get('cover_image') and not str(book.get('cover_image')).endswith(('default_cover.png', 'default_cover.svg')):
        cover_url = book.get('cover_image')
    elif book.get('cover_url') and not str(book.get('cover_url')).endswith(('default_cover.png', 'default_cover.svg')):
        cover_url = book.get('cover_url')
    else:
        cover_url = "/static/default_cover.svg"

    target_url = f"/read/{book_id}" if action_target == 'read' else f"/book/{book_id}"
    
    # File Type Badge
    file_type = str(book.get('file_type', 'E-BOOK')).upper()
    if file_type == 'E-BOOK' and book.get('formats'):
        formats_keys = list(book.get('formats', {}).keys())
        if formats_keys:
            file_type = formats_keys[0].upper()
    txt_col, bg_col = get_format_color(file_type)

    # Card Wrapper with GPU layout containment
    with ui.element('div').classes('relative w-full book-card-item'):
        with ui.link(target=target_url).classes(
            'w-full p-0 gap-0 border border-slate-200 shadow-xs '
            'hover:border-indigo-400 transition-colors '
            'rounded-2xl overflow-hidden bg-white no-underline flex flex-col'
        ):
            
            # Cover Container (Fluid 2:3 aspect ratio + explicit dimensions prevent CLS per PF3)
            with ui.element('div').classes('w-full aspect-[2/3] relative overflow-hidden bg-slate-100 flex items-center justify-center'):
                ui.image(cover_url).classes('w-full h-full object-cover') \
                    .props('loading=lazy decoding=async width=240 height=360 alt=""')
                
                # Format Badge overlay (zero backdrop-filter to prevent mobile GPU rasterizer lag)
                with ui.element('div').classes(f'absolute bottom-1.5 left-1.5 sm:bottom-2 sm:left-2 px-1.5 sm:px-2 py-0.5 rounded-md text-xs sm:text-xs font-black tracking-wider border shadow-xs {txt_col} {bg_col}'):
                    ui.label(file_type)
                
            # Content Info
            progress_val = book.get('progress_percent')
            if progress_val is None and isinstance(book.get('reading_progress'), dict):
                progress_val = book['reading_progress'].get('progress_percent')

            with ui.column().classes('p-2.5 sm:p-3.5 gap-1 w-full flex-grow justify-between bg-white'):
                with ui.column().classes('gap-0.5 w-full'):
                    ui.label(title).classes('font-bold text-xs sm:text-sm text-slate-800 leading-snug line-clamp-2 min-h-[2rem] sm:min-h-[2.5rem]')
                    ui.label(author_display).classes('text-xs text-slate-500 font-medium truncate w-full')
                    ui.label(source_campus).classes('text-xs text-indigo-700 font-semibold truncate w-full')
                
                # Zeigarnik Effect: Visual Progress Indicator for Active Reading
                if progress_val is not None and float(progress_val) > 0:
                    pct = min(100, max(0, round(float(progress_val))))
                    with ui.row().classes('w-full items-center justify-between gap-1 mt-1 pt-1 border-t border-slate-100'):
                        with ui.element('div').classes('flex-1 bg-slate-100 h-1.5 rounded-full overflow-hidden border border-slate-200/50'):
                            ui.element('div').classes('bg-indigo-600 h-full rounded-full transition-all').style(f'width: {pct}%')
                        ui.label(f"{pct}%").classes('text-xs font-extrabold text-indigo-600 shrink-0')

        # Keep the admin delete action separate from the catalog link.
        if on_delete:
            with ui.button(icon='delete', on_click=lambda b_id=book_id, t=title: on_delete(b_id, t)) \
                    .props('flat round dense color=red size=sm aria-label="Delete item"') \
                    .classes('absolute top-1.5 right-1.5 sm:top-2 sm:right-2 libre-touch-target flex items-center justify-center bg-white/95 shadow-md z-20'):
                ui.tooltip('Delete Book')
