"""Regression tests for the refactored topic-first Study Planner UI and source handoff."""

from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestStudyPlannerRefactor(unittest.TestCase):
    def test_duplicate_top_level_study_entries_removed(self):
        src = (REPO_ROOT / 'ui' / 'pages' / 'planner.py').read_text(encoding='utf-8')
        self.assertNotIn('planner-entry-multiple-choice', src)
        self.assertNotIn('planner-entry-flashcards', src)
        self.assertNotIn('planner-open-mc-btn', src)
        self.assertNotIn('planner-open-fc-btn', src)
        self.assertNotIn('Target: {date_str}', src)
        self.assertNotIn('No target date', src)

    def test_format_target_date_hides_unset_sentinels(self):
        from ui.pages.planner import _format_target_date

        for empty_val in (None, '', '   ', 'No date', 'no date', 'No target date', 'none'):
            self.assertIsNone(_format_target_date(empty_val))
        self.assertEqual(_format_target_date('2026-12-20'), '2026-12-20')
        self.assertEqual(_format_target_date(' 2027-01-15 '), '2027-01-15')

    def test_staged_topic_upload_round_trips_and_pops_once(self):
        from ui.pages.planner_study_mode import pop_staged_topic_upload, stage_topic_upload

        stage_topic_upload('topic-abc', 'notes.pdf', b'%PDF-1.4')
        payload = pop_staged_topic_upload('topic-abc')
        self.assertIsNotNone(payload)
        self.assertEqual(payload['filename'], 'notes.pdf')
        self.assertEqual(payload['content'], b'%PDF-1.4')
        self.assertIsNone(pop_staged_topic_upload('topic-abc'))

    def test_compact_card_metadata_and_state_aware_actions_present(self):
        src = (REPO_ROOT / 'ui' / 'pages' / 'planner.py').read_text(encoding='utf-8')
        self.assertIn("'+ Q&A'", src)
        self.assertIn("'+ Flashcards'", src)
        self.assertIn("'Q&A'", src)
        self.assertIn("'Flashcards'", src)
        self.assertIn('No study sets yet', src)
        self.assertIn('ui.grid(columns=2)', src)
        self.assertIn('line-clamp-2', src)
        self.assertIn('confirm-delete-topic-btn', src)
        self.assertIn('new-topic-source-toggle', src)
        self.assertIn('planner-empty-state', src)


if __name__ == '__main__':
    unittest.main()
