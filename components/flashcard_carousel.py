"""3D interactive FlashcardCarousel component for Libre-Library Study Planner."""

from __future__ import annotations

import random
from typing import Callable, Dict, List, Optional

from nicegui import ui


class FlashcardCarousel(ui.element):
    """3D interactive flashcard carousel with keyboard shortcuts scoped to the active page."""

    def __init__(
        self,
        cards: List[Dict],
        is_active: Optional[Callable[[], bool]] = None,
        source_book_id: Optional[str] = None,
    ):
        super().__init__('div')
        self.original_cards = list(cards) if cards else []
        self.cards = list(self.original_cards)
        self.current_index = 0
        self._is_flipped = False
        self._is_active = is_active or (lambda: True)
        self.source_book_id = source_book_id
        self._keyboard = ui.keyboard(on_key=self._handle_key)
        self.classes('w-full flex flex-col items-center justify-center')
        self.render()

    def deactivate(self):
        self._is_active = lambda: False
        try:
            self._keyboard.active = False
        except Exception:
            pass

    def get_text(self, side: str) -> str:
        if not self.cards or self.current_index >= len(self.cards):
            return 'No Data'
        c = self.cards[self.current_index]
        if side == 'q':
            return c.get('q') or c.get('question') or c.get('front') or 'No Question'
        return c.get('a') or c.get('answer') or c.get('back') or 'No Answer'

    def render(self):
        self.clear()

        if not self.cards:
            with self:
                ui.icon('school', size='3.5rem').classes('text-slate-600 mb-2')
                ui.label('No flashcards found in this study deck.').classes('text-slate-600 text-sm')
            return

        with self:
            total_cards = len(self.cards)
            current_num = self.current_index + 1
            pct = round((current_num / max(total_cards, 1)) * 100)

            with ui.column().classes('items-center gap-1.5 mb-4 sm:mb-6 w-full max-w-xl px-2'):
                with ui.row().classes('w-full justify-between items-center text-xs font-bold text-slate-600 px-1'):
                    with ui.row().classes('items-center gap-1.5'):
                        ui.icon('style', size='xs').classes('text-indigo-600')
                        ui.label(f'Card {current_num} of {total_cards}').classes('tracking-wide text-slate-700')
                    ui.label(f'{pct}% Complete').classes('text-indigo-600 font-extrabold')

                ui.linear_progress(value=current_num / max(total_cards, 1))\
                    .props('rounded color=indigo size=6px track-color=grey-3').classes('w-full shadow-xs')

            card_container = ui.card().classes(
                'w-full max-w-xl h-72 sm:h-80 md:h-[350px] relative cursor-pointer no-shadow border-0 bg-transparent select-none'
            ).on('click', self.flip)
            card_container.style('perspective: 1200px;')

            with card_container:
                self.front = ui.column().classes(
                    'absolute inset-0 w-full h-full bg-white border border-slate-200/90 shadow-lg hover:shadow-xl '
                    'rounded-3xl items-center justify-between p-6 sm:p-8 text-center transition-shadow duration-300'
                )
                self.front.style('backface-visibility: hidden; transition: transform 0.55s cubic-bezier(0.4, 0, 0.2, 1); transform-style: preserve-3d;')

                with self.front:
                    with ui.row().classes('w-full justify-between items-center mb-2'):
                        ui.label('QUESTION').classes('text-xs font-extrabold tracking-widest text-indigo-600 bg-indigo-50 px-2.5 py-0.5 rounded-full border border-indigo-100')
                        ui.label(f'#{current_num}').classes('text-xs font-bold text-slate-600')

                    with ui.column().classes('w-full flex-grow items-center justify-center overflow-y-auto my-auto px-2 max-h-[190px]'):
                        ui.label(self.get_text('q')).classes('text-base sm:text-xl font-semibold text-slate-800 leading-snug break-words')

                    with ui.row().classes('items-center gap-1 text-xs text-slate-600 mt-2'):
                        ui.icon('touch_app', size='xs').classes('text-slate-600')
                        ui.label('Click card or press Spacebar to flip').classes('font-medium')

                self.back = ui.column().classes(
                    'absolute inset-0 w-full h-full bg-gradient-to-br from-indigo-600 via-indigo-700 to-indigo-800 '
                    'shadow-xl rounded-3xl items-center justify-between p-6 sm:p-8 text-center'
                )
                self.back.style('backface-visibility: hidden; transition: transform 0.55s cubic-bezier(0.4, 0, 0.2, 1); transform: rotateY(180deg); transform-style: preserve-3d;')

                with self.back:
                    with ui.row().classes('w-full justify-between items-center mb-2'):
                        ui.label('EXPLANATION & ANSWER').classes('text-xs font-extrabold tracking-widest text-white bg-white/20 px-2.5 py-0.5 rounded-full')
                        ui.label(f'#{current_num}').classes('text-xs font-bold text-indigo-200')

                    with ui.column().classes('w-full flex-grow items-center justify-center overflow-y-auto my-auto px-2 max-h-[190px]'):
                        ui.label(self.get_text('a')).classes('text-sm sm:text-lg font-medium text-white leading-relaxed break-words')
                        source = self.cards[self.current_index].get('source')
                        if isinstance(source, dict):
                            kind = 'EPUB section' if source['kind'] == 'chapter' else source['kind'].capitalize()
                            location = f"{kind} {source['number']}" if source['kind'] != 'document' else 'Document'
                            if source.get('ocr'):
                                location += ' (scanned text)'
                            with ui.row().classes('items-center justify-center gap-2 flex-wrap mt-1'):
                                ui.label(location).classes('text-xs font-medium text-indigo-200')
                                if self.source_book_id:
                                    page_num = source.get('number')
                                    reader_url = (
                                        f'/read/{self.source_book_id}?page={page_num}'
                                        if isinstance(page_num, int) and page_num >= 1
                                        else f'/read/{self.source_book_id}'
                                    )
                                    ui.button('Open in Reader', icon='menu_book').props(
                                        f'flat dense rounded-lg color=white size=xs href="{reader_url}" '
                                        f'data-testid="fc-open-reader-btn"'
                                    ).on('click.stop', lambda: None).classes('text-xs font-bold bg-white/15 px-2')

                    with ui.row().classes('items-center gap-1 text-xs text-indigo-200 mt-2'):
                        ui.icon('sync', size='xs').classes('text-indigo-200')
                        ui.label('Click card or press Spacebar to flip back').classes('font-medium')

            with ui.row().classes('mt-4 sm:mt-6 gap-2 sm:gap-4 items-center justify-center flex-wrap w-full max-w-xl'):
                ui.button(icon='arrow_back', on_click=self.prev_card)\
                    .props('round flat color=indigo size=md aria-label="Previous Card (Left Arrow)"')\
                    .tooltip('Previous Card (Left Arrow)')\
                    .classes('bg-white border border-slate-200 shadow-xs hover:bg-slate-50')

                ui.button('Flip Card', icon='sync', on_click=self.flip)\
                    .props('unelevated rounded-xl color=indigo size=md')\
                    .classes('px-6 sm:px-8 font-bold min-h-[44px] shadow-sm hover:shadow-md transition-all')\
                    .tooltip('Flip Card (Spacebar)')

                ui.button(icon='arrow_forward', on_click=self.next_card)\
                    .props('round flat color=indigo size=md aria-label="Next Card (Right Arrow)"')\
                    .tooltip('Next Card (Right Arrow)')\
                    .classes('bg-white border border-slate-200 shadow-xs hover:bg-slate-50')

                ui.button(icon='shuffle', on_click=self.shuffle_cards)\
                    .props('round flat color=grey-7 size=sm aria-label="Shuffle Deck"')\
                    .tooltip('Shuffle Deck')\
                    .classes('ml-2 bg-white border border-slate-200 shadow-xs hover:bg-slate-50')

                ui.button(icon='replay', on_click=self.reset_deck)\
                    .props('round flat color=grey-7 size=sm aria-label="Restart from Card 1"')\
                    .tooltip('Restart from Card 1')\
                    .classes('bg-white border border-slate-200 shadow-xs hover:bg-slate-50')

        self._apply_rotation()

    def _handle_key(self, e):
        try:
            if not self._is_active() or getattr(self, 'is_deleted', False):
                return
            if not e.action.keydown or e.action.repeat:
                return
            key = e.key.name if hasattr(e.key, 'name') else str(e.key)
            if key in ('Space', ' '):
                self.flip()
            elif key in ('ArrowRight', 'Right'):
                self.next_card()
            elif key in ('ArrowLeft', 'Left'):
                self.prev_card()
        except Exception:
            pass

    def flip(self):
        self._is_flipped = not self._is_flipped
        self._apply_rotation()

    def _apply_rotation(self):
        if hasattr(self, 'front') and hasattr(self, 'back'):
            front_rot = 'rotateY(180deg)' if self._is_flipped else 'rotateY(0deg)'
            back_rot = 'rotateY(0deg)' if self._is_flipped else 'rotateY(180deg)'
            base = 'backface-visibility: hidden; transition: transform 0.55s cubic-bezier(0.4, 0, 0.2, 1); '
            self.front.style(f'{base}transform: {front_rot};')
            self.back.style(f'{base}transform: {back_rot};')

    def next_card(self):
        if not self.cards:
            return
        self.current_index = (self.current_index + 1) % len(self.cards)
        self._is_flipped = False
        self.render()

    def prev_card(self):
        if not self.cards:
            return
        self.current_index = (self.current_index - 1) % len(self.cards)
        self._is_flipped = False
        self.render()

    def shuffle_cards(self):
        if len(self.cards) > 1:
            random.shuffle(self.cards)
            self.current_index = 0
            self._is_flipped = False
            ui.notify('Deck shuffled!', type='info', duration=2)
            self.render()

    def reset_deck(self):
        self.cards = list(self.original_cards)
        self.current_index = 0
        self._is_flipped = False
        self.render()
