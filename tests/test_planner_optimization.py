import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import AsyncMock, patch

import fitz
from docx import Document
from ebooklib import epub
from pptx import Presentation

from core.services.planner_service import planner_service


class TestOfflineDeck(unittest.IsolatedAsyncioTestCase):
    async def test_pdf_deck_includes_later_pages_without_inference(self):
        with TemporaryDirectory() as folder, fitz.open() as document:
            for number in range(1, 122):
                page = document.new_page()
                if number == 1:
                    text = 'Latency is defined as the time between a request and its response.'
                elif number == 61:
                    text = 'Throughput is defined as the amount of work completed per unit of time.'
                elif number == 121:
                    text = 'Jitter is defined as the variation in the delay between packets.'
                else:
                    text = 'Computer networks'
                page.insert_text((50, 50), text)
            path = Path(folder) / 'networking.pdf'
            document.save(path)
            with (
                patch('core.ai_engine.llm_engine.tars_engine.create_completion',
                      side_effect=AssertionError('Flashcards must work without TARS')) as llm,
                patch('core.services.planner_service.mongo_db.save_deck',
                      new_callable=AsyncMock, return_value=True) as save,
            ):
                success, message = await planner_service.generate_deck('networking', path, quantity=3)
            llm.assert_not_called()
            self.assertTrue(success, message)
            cards = save.await_args.args[2]
            self.assertEqual([card['source']['number'] for card in cards], [1, 61, 121])
            self.assertEqual(cards[-1]['a'], 'the variation in the delay between packets.')


    async def test_uploaded_notes_create_grounded_definition_and_cloze_cards(self):
        notes = (
            b'Latency is the time between a request and a response.\n'
            b'Latency is defined as the time between a request and a response.\n'
            b'It stores recently accessed pages for faster retrieval.\n'
            b'The cache stores recently accessed pages for faster retrieval.\n'
            b'The cache stores pages already found in the cache.\n'
            b'Note: Review the following chapter before class.\n'
        )
        with patch('core.services.planner_service.mongo_db.save_deck', new_callable=AsyncMock, return_value=True) as save:
            success, message = await planner_service.generate_deck('notes', notes)
        self.assertTrue(success, message)
        cards = save.await_args.args[2]
        self.assertEqual([(c['q'], c['a']) for c in cards], [
            ('Define Latency.', 'the time between a request and a response.'),
            ('____ stores recently accessed pages for faster retrieval.', 'The cache'),
        ])
        self.assertEqual(cards[1]['source']['kind'], 'section')
        self.assertEqual(cards[1]['source']['excerpt'],
                         'The cache stores recently accessed pages for faster retrieval.')

    async def test_epub_cards_follow_reading_order_and_skip_navigation(self):
        book = epub.EpubBook()
        book.set_identifier('offline-cards-test')
        book.set_title('Networks')
        book.set_language('en')
        first = epub.EpubHtml(title='Definitions', file_name='first.xhtml')
        first.content = '<h1>Definitions</h1><p><strong>Latency</strong> refers to the time before a response.</p>'
        last = epub.EpubHtml(title='Review', file_name='last.xhtml')
        last.content = '<h1>Review</h1><p>Jitter is the variation in delay between packets.</p>'
        appendix = epub.EpubHtml(title='Appendix', file_name='appendix.xhtml')
        appendix.content = '<p>Navigation refers to the way learners move around the site.</p>'
        for item in (last, appendix, first):
            book.add_item(item)
        book.toc = [first, last]
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        book.spine = ['nav', first, last, (appendix.id, 'no')]
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'networks.epub'
            epub.write_epub(path, book)
            with patch('core.services.planner_service.mongo_db.save_deck', new_callable=AsyncMock, return_value=True) as save:
                success, message = await planner_service.generate_deck('epub', path)
        self.assertTrue(success, message)
        cards = save.await_args.args[2]
        self.assertEqual([c['q'] for c in cards], ['Define Latency.', 'Define Jitter.'])
        self.assertEqual([c['source']['number'] for c in cards], [1, 2])

    async def test_document_sections_and_slides_keep_their_source_locations(self):
        definitions = (
            'Latency is the time between a request and a response.',
            'Jitter is the variation in delay between packets.',
        )
        document = Document()
        presentation = Presentation()
        for title, definition in zip(('Timing', 'Variation'), definitions, strict=True):
            document.add_heading(title, level=1)
            document.add_paragraph(definition)
            slide = presentation.slides.add_slide(presentation.slide_layouts[1])
            slide.shapes.title.text = title
            slide.placeholders[1].text = definition
        with TemporaryDirectory() as folder:
            for kind, suffix, source in (('section', '.docx', document), ('slide', '.pptx', presentation)):
                with self.subTest(kind=kind):
                    path = Path(folder) / ('networks' + suffix)
                    source.save(str(path))
                    with patch('core.services.planner_service.mongo_db.save_deck',
                               new_callable=AsyncMock, return_value=True) as save:
                        success, message = await planner_service.generate_deck(kind, path)
                    self.assertTrue(success, message)
                    cards = save.await_args.args[2]
                    self.assertEqual([card['q'] for card in cards], ['Define Latency.', 'Define Jitter.'])
                    self.assertEqual([(card['source']['kind'], card['source']['number']) for card in cards],
                                     [(kind, 1), (kind, 2)])

    async def test_quantity_cap_and_even_coverage_for_pdf_with_wrapped_text(self):
        with TemporaryDirectory() as folder, fitz.open() as document:
            for number in range(1, 41):
                page = document.new_page()
                page.insert_text((50, 50), f"Protocol {number} is a communication method\nused by clients and servers.")
            path = Path(folder) / 'protocols.pdf'
            document.save(path)
            with patch('core.services.planner_service.mongo_db.save_deck', new_callable=AsyncMock, return_value=True) as save:
                success, message = await planner_service.generate_deck('spread', path, quantity=5)
                self.assertTrue(success, message)
                save.assert_awaited_once()
                cards = save.await_args.args[2]
                self.assertEqual([c['source']['number'] for c in cards], [1, 11, 21, 30, 40])
                self.assertEqual(cards[-1]['a'], 'a communication method used by clients and servers.')
                self.assertEqual(save.await_args.kwargs['coverage'], {'readable_units': 40, 'total_pages': 40})

                success, message = await planner_service.generate_deck('cap', path, quantity=50)
                self.assertTrue(success, message)
                self.assertEqual(len(save.await_args.args[2]), 30)

    async def test_cancel_before_save_leaves_existing_deck_alone(self):
        cancelled = Event()

        def on_status(message):
            if message.startswith('Saving'):
                cancelled.set()

        with patch('core.services.planner_service.mongo_db.save_deck', new_callable=AsyncMock) as save:
            success, message = await planner_service.generate_deck(
                'cancelled', b'Jitter is the variation in delay between packets.',
                cancel_event=cancelled, on_status=on_status,
            )
        self.assertTrue(cancelled.is_set())
        self.assertFalse(success)
        self.assertIn('cancelled', message)
        save.assert_not_awaited()

    async def test_unusable_text_does_not_save_an_empty_deck(self):
        with patch('core.services.planner_service.mongo_db.save_deck', new_callable=AsyncMock) as save:
            success, message = await planner_service.generate_deck('empty', b'# Lecture notes\n\n1.\n2.')
        self.assertFalse(success)
        self.assertIn('No usable', message)
        save.assert_not_awaited()

    async def test_failed_save_is_reported(self):
        with patch('core.services.planner_service.mongo_db.save_deck', new_callable=AsyncMock, return_value=False):
            success, message = await planner_service.generate_deck(
                'save_error', b'Jitter is the variation in delay between packets.',
            )
        self.assertFalse(success)
        self.assertIn('could not be saved', message)


if __name__ == '__main__':
    unittest.main()
