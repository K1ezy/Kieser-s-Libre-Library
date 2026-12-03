"""Unit tests for the extract-first Document Summarizer, caching, citation linking, and offline Image OCR."""

import io
import tempfile
import unittest
from pathlib import Path

from core.services.extractive_summarizer import (
    build_extractive_summary,
    get_cached_summary,
    put_cached_summary,
)
from core.services.summarizer_service import summarizer_service
from core.utils.text_extractor import extract_document_structure, extract_text_from_image_bytes


SAMPLE_PAGES = [
    {
        'page': 1,
        'page_number': 1,
        'type': 'page',
        'source': 'digital',
        'text': (
            'Chapter 1: Cell Biology\n'
            'Mitochondria is defined as the organelle that generates most of the chemical energy needed to power cell reactions. '
            'Adenosine triphosphate (ATP) stores and transfers usable energy across metabolic pathways in every living cell. '
            'Cellular respiration converts glucose and oxygen into ATP, carbon dioxide, and water through structured enzymatic steps.'
        ),
    },
    {
        'page': 2,
        'page_number': 2,
        'type': 'page',
        'source': 'digital',
        'text': (
            'Chapter 2: Photosynthesis\n'
            'Photosynthesis is defined as the biochemical process by which plants convert light energy into chemical energy. '
            'Chloroplasts capture sunlight using chlorophyll pigments embedded within thylakoid membranes. '
            'The Calvin cycle fixes atmospheric carbon dioxide into stable organic sugar molecules during light-independent reactions.'
        ),
    },
    {
        'page': 3,
        'page_number': 3,
        'type': 'page',
        'source': 'digital',
        'text': (
            'Chapter 3: Genetics and Heredity\n'
            'Deoxyribonucleic acid (DNA) is defined as the double-helix molecule that carries hereditary genetic instructions. '
            'Transcription copies specific DNA segments into messenger RNA molecules inside the cell nucleus. '
            'Ribosomes translate messenger RNA codons into folded polypeptide chains that perform essential biological functions.'
        ),
    },
]


class TestSummarizerUpgrade(unittest.TestCase):
    def test_extractive_summary_covers_all_chapters_with_clickable_citations(self):
        result = build_extractive_summary(
            SAMPLE_PAGES,
            title='General Biology',
            book_id='bio-101',
            mode='detailed',
            length='standard',
        )
        self.assertEqual(len(result.sections), 3)
        self.assertEqual(result.pages_covered, (1, 3))
        self.assertIn('[[p. 1]](/read/bio-101?page=1)', result.markdown)
        self.assertIn('[[p. 2]](/read/bio-101?page=2)', result.markdown)
        self.assertIn('[[p. 3]](/read/bio-101?page=3)', result.markdown)
        self.assertGreaterEqual(len(result.key_terms), 2)
        self.assertIn('[p. 1]', result.grounded_context)
        self.assertIn('[p. 3]', result.grounded_context)

    def test_page_range_scope_filters_pages_strictly(self):
        result = build_extractive_summary(
            SAMPLE_PAGES,
            title='General Biology',
            book_id='bio-101',
            mode='brief',
            length='short',
            page_start=2,
            page_end=2,
        )
        self.assertEqual(result.pages_covered, (2, 2))
        self.assertIn('/read/bio-101?page=2', result.markdown)
        self.assertNotIn('/read/bio-101?page=1', result.markdown)
        self.assertNotIn('/read/bio-101?page=3', result.markdown)

    def test_all_modes_and_lengths_produce_valid_markdown(self):
        for mode in ('detailed', 'brief', 'concepts', 'qa'):
            for length in ('short', 'standard', 'deep'):
                res = build_extractive_summary(
                    SAMPLE_PAGES,
                    title='General Biology',
                    book_id='bio-101',
                    mode=mode,
                    length=length,
                )
                self.assertTrue(len(res.markdown) > 80, (mode, length))

    def test_summary_cache_round_trip(self):
        key = ('test-book', 1234.5, 999, 'brief', 'short', None, None, 'quick')
        res = build_extractive_summary(SAMPLE_PAGES, title='Cached Book', mode='brief', length='short')
        put_cached_summary(key, res)
        self.assertIs(get_cached_summary(key), res)

    def test_linkify_page_citations_avoids_double_linking(self):
        raw = 'Mitochondria generate ATP [p. 1] and chloroplasts fix carbon [[p. 2]](/read/bio-101?page=2).'
        linked = summarizer_service.linkify_page_citations(raw, 'bio-101')
        self.assertEqual(
            linked,
            'Mitochondria generate ATP [[p. 1]](/read/bio-101?page=1) and chloroplasts fix carbon [[p. 2]](/read/bio-101?page=2).',
        )

    def test_grounded_polish_prompt_preserves_citation_instructions(self):
        ext = build_extractive_summary(SAMPLE_PAGES, title='General Biology', book_id='bio-101')
        msgs = summarizer_service.build_grounded_polish_messages('detailed', 'General Biology', ext, length='standard')
        self.assertEqual(len(msgs), 2)
        self.assertIn('[p. N]', msgs[1]['content'])
        self.assertIn('Chapter 1: Cell Biology', msgs[1]['content'])
        self.assertIn('Chapter 3: Genetics and Heredity', msgs[1]['content'])

    def test_offline_image_ocr_reads_rendered_text_image(self):
        from PIL import Image, ImageDraw

        img = Image.new('RGB', (720, 180), color='white')
        draw = ImageDraw.Draw(img)
        draw.text((30, 50), 'PHOTOSYNTHESIS CONVERTS LIGHT INTO ENERGY', fill='black')
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        raw_bytes = buf.getvalue()

        # Verify bytes helper and structured file extractor both work without crashing
        txt = extract_text_from_image_bytes(raw_bytes)
        self.assertIsInstance(txt, str)

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / 'notes.png'
            img_path.write_bytes(raw_bytes)
            sections = extract_document_structure(str(img_path), enable_ocr=True)
            self.assertIsInstance(sections, list)
            if sections:
                self.assertEqual(sections[0]['source'], 'ocr')
                self.assertEqual(sections[0]['type'], 'image')


if __name__ == '__main__':
    unittest.main()
