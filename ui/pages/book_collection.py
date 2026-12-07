from nicegui import ui, app
import json
import logging
import urllib.parse
from typing import Dict, Any, List, Optional
from datetime import datetime
from components.catalog_status_tabs import render_catalog_status_tabs
from components.sidebar import sidebar
from components.header import header
from components.pull_to_refresh import pull_to_refresh
from components.skeleton import skeleton_book_grid
from components.book_card import book_card
from components.ui import EmptyState
from core.database.mongo_manager import mongo_db
from core.auth.jwt_handler import get_current_user_role

logger = logging.getLogger("LIBRE_LIBRARY_COLLECTION")

def to_timestamp(val: Any) -> float:
    """Safely normalizes any date, timestamp, or string representation to a float timestamp."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, datetime):
        return val.timestamp()
    if isinstance(val, str):
        try:
            return datetime.fromisoformat(val.replace('Z', '+00:00')).timestamp()
        except Exception:
            try:
                return float(val)
            except Exception:
                return 0.0
    return 0.0

class BookCollection:
    """
    Optimized Library Collection with server-side queries, reading status tabs,
    custom shelves, resilient datetime sorting, and zero bottom navigation.
    """
    def __init__(
        self,
        *,
        initial_q: str = '',
        initial_fmt: str = 'All',
        initial_shelf: str = 'All',
        initial_sort: str = 'Newest',
        initial_tab: str = 'all',
    ):
        self.books: List[Dict[str, Any]] = []
        self.filtered_list: List[Dict[str, Any]] = []
        self.total_catalog_books: int = 0
        self.total_matches: int = 0
        self.user_progress: Dict[str, Dict[str, Any]] = {}
        self.user_favorites: set = set()
        self.batch_size = 28
        self.current_page = 1
        self.current_index = 0
        self._query_seq = 0
        self._catalog_proj = {
            "_id": 0, "id": 1, "title": 1, "display_author": 1, "authors": 1,
            "file_type": 1, "formats": 1, "cover_image": 1, "custom_shelf": 1,
            "added_at": 1, "created_at": 1, "is_favorite": 1,
            "source_campus": 1,
        }

        valid_sorts = {'Newest', 'Oldest', 'A-Z', 'Author'}
        valid_tabs = {'all', 'favorites', 'reading', 'want_to_read', 'completed'}
        self.state = {
            'search_term': (initial_q or '').strip(),
            'sort_by': initial_sort if initial_sort in valid_sorts else 'Newest',
            'format_filter': (initial_fmt or 'All'),
            'shelf_filter': (initial_shelf or 'All'),
            'author_filter': 'All',
            'campus_filter': 'All',
            'status_tab': initial_tab if initial_tab in valid_tabs else 'all',
        }

        self.unique_formats = ['All', 'PDF', 'EPUB', 'DOCX', 'PPTX', 'TXT']
        self.unique_shelves = ['All']
        self.unique_authors = ['All']
        self.unique_campuses = ['All']

        # UI References
        self.grid_container = None
        self.load_more_btn = None
        self.hero_count_label = None
        self.format_select = None
        self.shelf_select = None
        self.author_select = None
        self.campus_select = None
        self.sort_select = None
        self.search_input = None
        self.active_filter_summary = None
        self.filters_summary_row = None
        self.status_tab_container = None

    @property
    def search_query(self) -> str:
        return str(self.state.get('search_term') or '')

    def _status_tab_book_ids(self) -> Optional[List[str]]:
        st = self.state.get('status_tab', 'all')
        if st == 'favorites':
            return sorted(self.user_favorites)
        if st == 'reading':
            return [bid for bid, p in self.user_progress.items() if p.get('status') in ('reading', 'currently_reading')]
        if st == 'want_to_read':
            return [bid for bid, p in self.user_progress.items() if p.get('status') in ('want_to_read', 'to_read')]
        if st == 'completed':
            return [bid for bid, p in self.user_progress.items() if p.get('status') in ('completed', 'done')]
        return None

    def reset_filters(self):
        """Clears all active search and filter constraints."""
        self.state['search_term'] = ''
        self.state['format_filter'] = 'All'
        self.state['shelf_filter'] = 'All'
        self.state['author_filter'] = 'All'
        self.state['campus_filter'] = 'All'
        self.state['sort_by'] = 'Newest'
        self.state['status_tab'] = 'all'
        if self.search_input:
            self.search_input.value = ''
        if self.format_select:
            self.format_select.value = 'All'
        if self.shelf_select:
            self.shelf_select.value = 'All'
        if self.author_select:
            self.author_select.value = 'All'
        if self.campus_select:
            self.campus_select.value = 'All'
        if self.sort_select:
            self.sort_select.value = 'Newest'
        self.render_status_tabs()
        self.apply_filters_and_sort()

    async def load_books(self):
        """Loads catalog facets, total counts, user reading statuses, and page 1 from MongoDB."""
        if 'search_filter' in app.storage.client:
            self.state['search_term'] = app.storage.client.pop('search_filter')

        import asyncio

        try:
            uid = app.storage.user.get('user_id') or app.storage.user.get('token')
            tasks = [
                mongo_db.get_total_book_count(),
                mongo_db.get_catalog_facets(),
            ]
            if uid:
                tasks.append(mongo_db.get_reading_history(uid, limit=5000))
                tasks.append(mongo_db.get_user_favorite_book_ids(uid))

            results = await asyncio.gather(*tasks, return_exceptions=True)
            self.total_catalog_books = int(results[0]) if isinstance(results[0], int) else 0
            facets = results[1] if isinstance(results[1], dict) else {}

            if uid and len(results) >= 4:
                prog_list = results[2] if isinstance(results[2], list) else []
                fav_ids = results[3] if isinstance(results[3], list) else []
                self.user_progress = {p.get('book_id'): p for p in prog_list if p.get('book_id')}
                self.user_favorites = set(fav_ids)
            else:
                self.user_progress = {}
                self.user_favorites = set()

            self.unique_shelves = ['All'] + list(facets.get('shelves') or [])
            self.unique_authors = ['All'] + list(facets.get('authors') or [])
            self.unique_campuses = ['All'] + list(facets.get('campuses') or [])

            if self.shelf_select:
                self.shelf_select.options = self.unique_shelves
                if self.shelf_select.value not in self.unique_shelves:
                    self.shelf_select.value = 'All'
                self.shelf_select.update()

            if self.author_select:
                self.author_select.options = self.unique_authors
                if self.author_select.value not in self.unique_authors:
                    self.author_select.value = 'All'
                self.author_select.update()

            if self.campus_select:
                self.campus_select.options = self.unique_campuses
                if self.campus_select.value not in self.unique_campuses:
                    self.campus_select.value = 'All'
                self.campus_select.update()

            self.render_status_tabs()
            await self.fetch_catalog_page(reset=True)

        except Exception as e:
            logger.error(f"Error loading books: {e}", exc_info=True)
            ui.notify(f"Error loading library: {e}", type='negative')
            self.books = []
            self.filtered_list = []
            self.total_catalog_books = 0
            self.total_matches = 0
            # Clear shimmer placeholders so a failed load never leaves them spinning
            if self.grid_container:
                self.grid_container.clear()
                with self.grid_container:
                    with ui.column().classes('col-span-full items-center justify-center py-16 text-center'):
                        ui.icon('cloud_off', size='3em').classes('text-slate-300 mb-2')
                        ui.label("Couldn't load the library").classes('text-base font-bold text-slate-500')
                        ui.label("Pull down to refresh or try again shortly.").classes('text-xs text-slate-600 mt-1')

    def render_status_tabs(self):
        """Renders the segmented reading-status tab rail."""
        if not self.status_tab_container:
            return
        counts = {
            'all': self.total_catalog_books,
            'favorites': len(self.user_favorites),
            'reading': sum(1 for p in self.user_progress.values() if p.get('status') in ('reading', 'currently_reading')),
            'want_to_read': sum(1 for p in self.user_progress.values() if p.get('status') in ('want_to_read', 'to_read')),
            'completed': sum(1 for p in self.user_progress.values() if p.get('status') in ('completed', 'done')),
        }

        def on_select_tab(tid: str):
            self.state['status_tab'] = tid
            self.render_status_tabs()
            self.apply_filters_and_sort()

        render_catalog_status_tabs(
            self.status_tab_container,
            active_tab=self.state['status_tab'],
            counts=counts,
            on_select=on_select_tab,
        )

    def apply_filters_and_sort(self):
        """Schedules a fresh server-side MongoDB filtered query (page 1)."""
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.fetch_catalog_page(reset=True))
        except RuntimeError:
            pass

    async def fetch_catalog_page(self, *, reset: bool = True):
        """Executes server-side filtered & paginated query directly in MongoDB."""
        self._query_seq += 1
        seq = self._query_seq

        if reset:
            self.current_page = 1
            self.current_index = 0
            self.filtered_list = []

        res = await mongo_db.get_books_page(
            page=self.current_page,
            page_size=self.batch_size,
            sort_by=self.state['sort_by'],
            format_filter=self.state['format_filter'],
            shelf_filter=self.state['shelf_filter'],
            author_filter=self.state['author_filter'],
            campus_filter=self.state['campus_filter'],
            book_ids=self._status_tab_book_ids(),
            search_query=self.state['search_term'],
            projection=self._catalog_proj,
        )
        # Drop stale response if a newer filter/search was triggered while awaiting MongoDB
        if seq != self._query_seq:
            return

        batch = list(res.get('items') or [])
        self.total_matches = int(res.get('total') or 0)
        if reset:
            self.filtered_list = batch
            self.books = batch
            if self.grid_container:
                self.grid_container.clear()
        else:
            self.filtered_list.extend(batch)

        if self.hero_count_label:
            if self.total_matches == self.total_catalog_books:
                noun = 'book' if self.total_catalog_books == 1 else 'books'
                self.hero_count_label.text = f"{self.total_catalog_books} {noun} available"
            else:
                self.hero_count_label.text = f"Showing {self.total_matches} of {self.total_catalog_books} books"

        if self.active_filter_summary:
            is_filtered = (
                bool(self.state['search_term'].strip()) or
                self.state['format_filter'] != 'All' or
                self.state['shelf_filter'] != 'All' or
                self.state['author_filter'] != 'All' or
                self.state['campus_filter'] != 'All' or
                self.state['sort_by'] != 'Newest' or
                self.state['status_tab'] != 'all'
            )
            facets = [
                self.state[key] for key in ('format_filter', 'shelf_filter', 'author_filter', 'campus_filter')
                if self.state[key] != 'All'
            ]
            if self.state['sort_by'] != 'Newest':
                facets.append(f"Sort: {self.state['sort_by']}")
            self.active_filter_summary.text = ' · '.join(facets)
            if self.filters_summary_row:
                self.filters_summary_row.set_visibility(is_filtered)

        if reset:
            self._sync_url_query()

        self._render_batch(batch)

    def _sync_url_query(self):
        """Persist active catalog filters & sort order in the browser URL."""
        params = {}
        if self.state['search_term'].strip():
            params['q'] = self.state['search_term'].strip()
        if self.state['format_filter'] != 'All':
            params['fmt'] = self.state['format_filter']
        if self.state['shelf_filter'] != 'All':
            params['shelf'] = self.state['shelf_filter']
        if self.state['sort_by'] != 'Newest':
            params['sort'] = self.state['sort_by']
        if self.state['status_tab'] != 'all':
            params['tab'] = self.state['status_tab']
        qs = urllib.parse.urlencode(params)
        target = f"/books?{qs}" if qs else "/books"
        try:
            ui.run_javascript(
                f"if (window.history && window.history.replaceState) "
                f"window.history.replaceState(null, '', {json.dumps(target)});"
            )
        except Exception:
            pass

    async def load_more_batch(self):
        """Fetches and appends the next page of books from MongoDB."""
        if self.current_index >= self.total_matches:
            return
        self.current_page += 1
        await self.fetch_catalog_page(reset=False)

    def _render_batch(self, batch: List[Dict[str, Any]]):
        """Renders a batch of book cards (or the empty/no-matches state with Request-a-Book handoff)."""
        if not self.grid_container:
            return
        with self.grid_container:
            if not self.filtered_list:
                role = get_current_user_role()
                if self.total_catalog_books == 0:
                    if role in ('admin', 'librarian'):
                        EmptyState(
                            "No books in the catalog yet",
                            "Upload PDFs, EPUBs, or course handouts to build the library collection.",
                            icon="cloud_upload",
                            action_label="Add books",
                            action_href="/upload",
                            classes="col-span-full my-6",
                        )
                    else:
                        EmptyState(
                            "No books in the catalog yet",
                            "Need a textbook or reference? Submit a request to the library team.",
                            icon="post_add",
                            action_label="Ask a librarian",
                            action_href="/requisitions",
                            classes="col-span-full my-6",
                        )
                else:
                    EmptyState(
                        "No books match your filters",
                        "Try clearing your search terms or switching to another shelf or format.",
                        icon="menu_book",
                        classes="col-span-full my-6",
                    )

                    query_txt = (self.state.get('search_term') or '').strip()

                    def _request_missing_book(q: str = query_txt):
                        app.storage.user['request_book_title'] = q
                        ui.navigate.to('/requisitions')

                    with ui.row().classes('col-span-full justify-center -mt-3 mb-4'):
                        ui.button(
                            f'Request "{query_txt}" for the Library'
                            if query_txt
                            else "Can't find it? Request a Book",
                            icon='post_add',
                            on_click=_request_missing_book,
                        ).props('outline rounded-xl color=indigo no-caps data-testid="catalog-request-missing-btn"').classes(
                            'min-h-[44px] font-bold px-5 text-xs sm:text-sm'
                        )
                if self.load_more_btn:
                    self.load_more_btn.disable()
                    self.load_more_btn.text = 'End of Collection'
                return

            can_delete = get_current_user_role() in ('admin', 'librarian')
            delete_cb = self.prompt_delete if can_delete else None

            for book in batch:
                b_id = book.get('id')
                if b_id and b_id in self.user_progress:
                    book['progress_percent'] = self.user_progress[b_id].get('progress_percent')
                book_card(book, action_target='book', on_delete=delete_cb)

        self.current_index = len(self.filtered_list)

        if self.load_more_btn:
            if self.current_index >= self.total_matches:
                self.load_more_btn.disable()
                self.load_more_btn.text = 'End of Collection'
            else:
                self.load_more_btn.enable()
                self.load_more_btn.text = 'Load More Books'

    def prompt_delete(self, book_id: str, title: str):
        """Shows deletion confirmation dialog (admin/librarian restricted)."""
        if get_current_user_role() not in ('admin', 'librarian'):
            ui.notify("Administrator or Librarian privileges required to delete books.", type='warning')
            return

        with ui.dialog() as dialog, ui.card().classes('w-[calc(100vw-1.5rem)] max-w-md p-5 sm:p-6 rounded-2xl bg-white border border-slate-200 shadow-2xl'):
            ui.label(f"Delete '{title}'?").classes('text-base sm:text-lg font-bold text-rose-600')
            ui.label("This will permanently remove the file, metadata, and AI knowledge chunks.").classes('text-xs sm:text-sm text-slate-500 mt-1')

            with ui.row().classes('w-full justify-end gap-2.5 mt-5 sm:mt-6'):
                ui.button('Cancel', on_click=dialog.close).props('flat color=grey')

                async def confirm():
                    confirm_btn.props('loading')
                    if get_current_user_role() not in ('admin', 'librarian'):
                        ui.notify("Administrator or Librarian privileges required to delete books.", type='negative')
                        dialog.close()
                        return
                    success = await mongo_db.delete_book(book_id)
                    dialog.close()
                    if success:
                        ui.notify(f"Deleted '{title}'", type='positive')
                        await self.load_books()
                    else:
                        ui.notify("Failed to delete book", type='negative')

                confirm_btn = ui.button('Delete', color='red', on_click=confirm).props('unelevated font-bold rounded')
        dialog.open()


    def build_ui(self):
        drawer = sidebar()
        header(drawer_reference=drawer)
        pull_to_refresh()

        with ui.column().classes('libre-handheld-page w-full min-h-fit pt-[calc(4.5rem+env(safe-area-inset-top,0px))] px-3 sm:px-6 md:pt-24 md:px-10 max-w-[1700px] mx-auto'):

            # --- COMPACT WORKSPACE HEADER (Streamlined Document Workspace) ---
            with ui.row().classes('w-full justify-between items-center sm:mb-5 gap-2 sm:gap-3 flex-wrap'):
                with ui.row().classes('items-center gap-3'):
                    with ui.element('div').classes('p-2.5 rounded-xl bg-indigo-50 border border-indigo-100 text-indigo-600 shadow-xs shrink-0 flex items-center justify-center'):
                        ui.icon('local_library', size='sm')
                    with ui.column().classes('gap-0.5'):
                        with ui.row().classes('items-center gap-2.5 flex-wrap'):
                            ui.label('Catalog').classes('text-xl sm:text-2xl font-black text-slate-900 tracking-tight')
                            self.hero_count_label = ui.label('Loading collection...').classes(
                                'text-xs font-bold bg-indigo-50 text-indigo-700 px-2.5 py-0.5 rounded-full border border-indigo-200/80 shadow-xs'
                            )
                        ui.label('Search, filter, and organize your document collection and reading catalog.').classes('hidden sm:block text-xs sm:text-sm text-slate-500 font-medium')
                
                # Workspace Actions: OPDS Feed & Refresh
                with ui.row().classes('items-center gap-2'):
                    ui.button('OPDS Feed', icon='rss_feed', on_click=lambda: ui.run_javascript("""
                        navigator.clipboard.writeText(window.location.origin + '/opds');
                        alert('OPDS Catalog Feed URL copied: ' + window.location.origin + '/opds');
                    """)).props('flat dense rounded-xl text-color=slate-700 size=sm font-bold')\
                       .classes('libre-touch-target bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 shadow-xs')\
                       .tooltip('Copy OPDS Feed URL for KOReader / Moon+ Reader')

                    ui.button(icon='refresh', on_click=self.load_books)\
                        .props('flat dense round text-color=slate-700 size=sm aria-label="Reload Library Catalog"')\
                        .classes('libre-touch-target bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 shadow-xs')\
                        .tooltip('Reload Library Catalog')

            # --- FILTER & SEARCH CONTROL CENTER WINDOW ---
            with ui.card().classes('w-full bg-white border border-slate-200 p-2.5 sm:p-6 mb-1 sm:mb-8 rounded-2xl sm:rounded-3xl shadow-sm gap-2 sm:gap-4'):
                
                # 1. Search Bar & Summary
                self.search_input = ui.input(
                    label='Search catalog', placeholder='Title, author, or keyword',
                    on_change=lambda e: (self.state.update({'search_term': e.value}), self.apply_filters_and_sort()),
                ).bind_value(self.state, 'search_term').props(
                    'id=global-search-input outlined rounded-xl dense stack-label clearable bg-color=slate-50'
                ).classes('w-full text-sm libre-field-target')

                with ui.row().classes('w-full items-center gap-2 min-w-0 flex-wrap') as active_filters:
                    self.filters_summary_row = active_filters
                    self.active_filter_summary = ui.label('').classes(
                        'text-sm text-muted-ink min-w-0 break-words'
                    ).props('role=status aria-live=polite')
                    ui.button('Reset Filters', icon='restart_alt', on_click=self.reset_filters) \
                        .props('flat rounded-xl color=indigo size=sm no-caps font-bold').classes('text-sm min-h-[44px]')
                active_filters.set_visibility(False)

                # 2. Reading Status Tabs
                self.status_tab_container = ui.column().classes('w-full')

                with ui.expansion('Filters', icon='filter_list').classes(
                    'libre-disclosure w-full min-w-0 rounded-xl border border-slate-200'
                ).props('dense data-testid="catalog-filters"'):
                    # 3. Catalog filters
                    with ui.grid().classes('w-full grid-cols-2 md:grid-cols-5 gap-3 sm:gap-4 pt-3 border-t border-slate-100'):
                    
                        # Column 1: Format
                        with ui.column().classes('gap-1 w-full'):
                            with ui.row().classes('items-center gap-1.5 px-0.5'):
                                ui.icon('picture_as_pdf', size='14px').classes('text-indigo-600')
                                ui.label('Format').classes('text-xs font-bold text-slate-500 uppercase tracking-wider')
                            self.format_select = ui.select(self.unique_formats, value='All',
                                      on_change=lambda e: (self.state.update({'format_filter': e.value}), self.apply_filters_and_sort())) \
                                .props('outlined rounded-xl dense options-dense bg-color=slate-50').classes('w-full text-xs sm:text-sm font-medium')

                        # Column 2: Custom Shelf
                        with ui.column().classes('gap-1 w-full'):
                            with ui.row().classes('items-center gap-1.5 px-0.5'):
                                ui.icon('collections_bookmark', size='14px').classes('text-indigo-600')
                                ui.label('Custom Shelf').classes('text-xs font-bold text-slate-500 uppercase tracking-wider')
                            self.shelf_select = ui.select(self.unique_shelves, value='All',
                                      on_change=lambda e: (self.state.update({'shelf_filter': e.value}), self.apply_filters_and_sort())) \
                                .props('outlined rounded-xl dense options-dense bg-color=slate-50').classes('w-full text-xs sm:text-sm font-medium')

                        # Column 3: Author
                        with ui.column().classes('gap-1 w-full'):
                            with ui.row().classes('items-center gap-1.5 px-0.5'):
                                ui.icon('person', size='14px').classes('text-indigo-600')
                                ui.label('Author').classes('text-xs font-bold text-slate-500 uppercase tracking-wider')
                            self.author_select = ui.select(self.unique_authors, value='All',
                                      on_change=lambda e: (self.state.update({'author_filter': e.value}), self.apply_filters_and_sort())) \
                                .props('outlined rounded-xl dense options-dense bg-color=slate-50').classes('w-full text-xs sm:text-sm font-medium')

                        # Column 4: Source Campus
                        with ui.column().classes('gap-1 w-full'):
                            with ui.row().classes('items-center gap-1.5 px-0.5'):
                                ui.icon('location_on', size='14px').classes('text-indigo-600')
                                ui.label('Source Campus').classes('text-xs font-bold text-slate-500 uppercase tracking-wider')
                            self.campus_select = ui.select(
                                self.unique_campuses, value='All',
                                on_change=lambda e: (self.state.update({'campus_filter': e.value}), self.apply_filters_and_sort()),
                            ).props('outlined rounded-xl dense options-dense bg-color=slate-50').classes('w-full text-xs sm:text-sm font-medium')

                        # Column 5: Sort By
                        with ui.column().classes('gap-1 w-full'):
                            with ui.row().classes('items-center gap-1.5 px-0.5'):
                                ui.icon('swap_vert', size='14px').classes('text-indigo-600')
                                ui.label('Sort By').classes('text-xs font-bold text-slate-500 uppercase tracking-wider')
                            self.sort_select = ui.select(['Newest', 'Oldest', 'A-Z', 'Author'], value='Newest',
                                      on_change=lambda e: (self.state.update({'sort_by': e.value}), self.apply_filters_and_sort())) \
                                .props('outlined rounded-xl dense options-dense bg-color=slate-50').classes('w-full text-xs sm:text-sm font-medium')

            # --- BOOKS GRID (Fluid Auto-Adjusting Layout across all mobile & desktop viewports) ---
            with ui.column().classes('w-full mb-8'):
                with ui.element('div').classes('w-full fluid-book-grid grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-3 sm:gap-4') as self.grid_container:
                    # Shimmer placeholders shown until load_books() renders the real cards
                    skeleton_book_grid(count=12)

                with ui.row().classes('w-full justify-center mt-6'):
                    self.load_more_btn = ui.button('Load More Books', on_click=self.load_more_batch) \
                        .props('outline color=indigo rounded').classes('w-full sm:w-48 font-bold')

async def books_page(
    q: str = '',
    fmt: str = 'All',
    shelf: str = 'All',
    sort: str = 'Newest',
    tab: str = 'all',
):
    app.storage.client['page_path'] = '/books'
    page = BookCollection(
        initial_q=q,
        initial_fmt=fmt,
        initial_shelf=shelf,
        initial_sort=sort,
        initial_tab=tab,
    )
    page.build_ui()
    await page.load_books()
