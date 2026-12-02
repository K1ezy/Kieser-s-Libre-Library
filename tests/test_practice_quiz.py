import asyncio
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import AsyncMock, patch

import fitz

from core.database.repositories.planner_repository import PlannerRepository
from core.services.planner_service import planner_service
from core.services.quiz_attempt import QuizAttempt
from core.services.quiz_generation import validate_quiz_count


class _DuplicateKeyError(Exception):
    code = 11000


class _FakeDecksCollection:
    """In-memory Mongo-like collection supporting atomic $set/$setOnInsert and simulated first-save race."""

    def __init__(self, *, simulate_first_insert_race: bool = False):
        self.docs: dict[str, dict] = {}
        self._simulate_race = simulate_first_insert_race
        self._race_triggered = False

    async def update_one(self, flt: dict, update: dict, upsert: bool = False):
        task_id = flt["task_id"]
        if task_id not in self.docs:
            if not upsert:
                return
            if self._simulate_race and not self._race_triggered:
                self._race_triggered = True
                # Simulate another writer inserting the doc right before this upsert
                self.docs[task_id] = {"task_id": task_id, "id": f"deck-{task_id}"}
                raise _DuplicateKeyError("E11000 duplicate key error")
            self.docs[task_id] = {"task_id": task_id}
            for k, v in (update.get("$setOnInsert") or {}).items():
                self.docs[task_id].setdefault(k, v)
        for k, v in (update.get("$set") or {}).items():
            if "." in k:
                head, tail = k.split(".", 1)
                self.docs[task_id].setdefault(head, {})[tail] = v
            else:
                self.docs[task_id][k] = v

    async def find_one(self, flt: dict):
        doc = self.docs.get(flt["task_id"])
        return dict(doc) if doc is not None else None

    async def delete_many(self, flt: dict):
        self.docs.pop(flt["task_id"], None)


class _FakeTasksCollection:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    async def delete_one(self, flt: dict):
        self.docs.pop(flt["id"], None)


class _FakeDB(dict):
    def __init__(self, *, simulate_race: bool = False):
        super().__init__(
            decks=_FakeDecksCollection(simulate_first_insert_race=simulate_race),
            tasks=_FakeTasksCollection(),
            planner=_FakeTasksCollection(),
        )


class TestPracticeQuizGeneration(unittest.IsolatedAsyncioTestCase):
    async def test_small_lesson_with_three_related_concepts_builds_one_source_backed_question(self):
        lesson = (
            b"Network Metrics\n"
            b"Latency is defined as the time between a request and its response.\n"
            b"Throughput is defined as the amount of data delivered per unit of time.\n"
            b"Jitter is defined as the variation in packet delay.\n"
        )
        with (
            patch(
                "core.ai_engine.llm_engine.tars_engine.create_completion",
                side_effect=AssertionError("Practice quizzes must work without TARS"),
            ) as llm,
            patch(
                "core.services.planner_service.mongo_db.save_quiz",
                new_callable=AsyncMock,
                return_value=True,
            ) as save_quiz,
        ):
            success, message = await planner_service.generate_quiz("net-1", lesson, quantity=1)

        llm.assert_not_called()
        self.assertTrue(success, message)
        save_quiz.assert_awaited_once()
        questions = save_quiz.await_args.args[2]
        self.assertEqual(len(questions), 1)
        q = questions[0]
        self.assertEqual(len(q["choices"]), 3)
        choice_ids = [c["id"] for c in q["choices"]]
        choice_labels = [c["label"] for c in q["choices"]]
        self.assertEqual(len(set(choice_ids)), 3)
        self.assertEqual(len(set(choice_labels)), 3)
        self.assertIn(q["correct_choice_id"], choice_ids)
        self.assertEqual(q["source"]["kind"], "section")
        self.assertEqual(q["source"]["number"], 1)
        self.assertTrue(q["source"]["excerpt"])

    async def test_rejects_invalid_question_counts_at_service_interface(self):
        lesson = (
            b"Latency is defined as the time between a request and its response.\n"
            b"Throughput is defined as the amount of data delivered per unit of time.\n"
            b"Jitter is defined as the variation in packet delay.\n"
        )
        invalid_values = [None, "", "   ", 0, -5, 31, 100, 1.5, 10.0, "2.5", "abc", True, False]
        for bad in invalid_values:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_quiz_count(bad)
                with patch(
                    "core.services.planner_service.mongo_db.save_quiz",
                    new_callable=AsyncMock,
                ) as save_quiz:
                    success, message = await planner_service.generate_quiz("bad-count", lesson, quantity=bad)
                self.assertFalse(success)
                self.assertIn("1 to 30", message)
                save_quiz.assert_not_awaited()

    async def test_requests_1_and_30_and_includes_late_page_concepts_beyond_30_candidates(self):
        # 40 pages with 40 genuinely distinct concepts so candidate pool exceeds 30
        with TemporaryDirectory() as folder, fitz.open() as document:
            concepts = [
                ("Latency", "the elapsed interval between a request and its response."),
                ("Throughput", "the volume of completed payload delivered each second."),
                ("Jitter", "the statistical variation in arrival spacing across packets."),
                ("Bandwidth", "the maximum transmission capacity of a communication link."),
                ("Attenuation", "the gradual weakening of signal amplitude along a cable."),
                ("Congestion", "the buildup of queued traffic exceeding router capacity."),
                ("Fragmentation", "the splitting of oversized datagrams into smaller pieces."),
                ("Encapsulation", "the wrapping of payload bytes with protocol headers."),
                ("Multiplexing", "the combining of multiple streams onto one shared channel."),
                ("Switching", "the forwarding of frames across local bridge ports."),
                ("Routing", "the selection of paths across interconnected autonomous networks."),
                ("Subnetting", "the division of an address block into smaller logical ranges."),
                ("Anycast", "the delivery of traffic to the topologically nearest replica."),
                ("Multicast", "the simultaneous distribution of streams to subscribed hosts."),
                ("Broadcast", "the flooding of frames to every station on a segment."),
                ("Handshaking", "the initial negotiation of parameters before session transfer."),
                ("Pipelining", "the dispatch of consecutive commands without waiting individually."),
                ("Windowing", "the dynamic bounding of unacknowledged bytes in flight."),
                ("Checksumming", "the arithmetic verification of integrity over received octets."),
                ("Shaping", "the smoothing of bursty departures to honor rate limits."),
                ("Policing", "the immediate dropping of excess traffic beyond a contract."),
                ("Peering", "the direct mutual exchange of traffic between two operators."),
                ("Tunneling", "the carrying of one protocol inside another across transit links."),
                ("Bridging", "the linking of two local segments at the frame layer."),
                ("Caching", "the temporary retention of frequent objects closer to requesters."),
                ("Proxying", "the intermediation of client connections through a gateway host."),
                ("Loadbalancing", "the distribution of incoming requests across backend servers."),
                ("Failover", "the automatic shift of workloads to a standby replica."),
                ("Throttling", "the intentional slowing of client requests to protect stability."),
                ("Spoofing", "the falsification of source addresses inside forged headers."),
                ("Sniffing", "the passive capture of unencrypted frames on a shared medium."),
                ("Hijacking", "the unauthorized takeover of an active authenticated session."),
                ("Filtering", "the selective permitting or blocking of traffic using rules."),
                ("Mirroring", "the duplication of live switch traffic to an analyzer port."),
                ("Trunking", "the aggregation of multiple tagged virtual segments on one link."),
                ("Beaconing", "the periodic announcement of wireless access point presence."),
                ("Roaming", "the seamless handoff of a mobile client between access points."),
                ("Modulation", "the encoding of digital bits onto a carrier waveform."),
                ("Demodulation", "the recovery of original symbols from a received carrier."),
                ("Quorum", "the minimum number of agreeing nodes required for consensus."),
            ]
            for term, desc in concepts:
                page = document.new_page()
                page.insert_text((50, 50), "Networking Chapter")
                page.insert_text((50, 100), f"{term} is defined as a network concept that describes {desc}")
            path = Path(folder) / "big_networks.pdf"
            document.save(path)

            with (
                patch(
                    "core.ai_engine.llm_engine.tars_engine.create_completion",
                    side_effect=AssertionError("No LLM allowed"),
                ) as llm,
                patch(
                    "core.services.planner_service.mongo_db.save_quiz",
                    new_callable=AsyncMock,
                    return_value=True,
                ) as save_quiz,
            ):
                ok_1, msg_1 = await planner_service.generate_quiz("net-big-1", path, quantity=1)
                self.assertTrue(ok_1, msg_1)
                self.assertEqual(len(save_quiz.await_args.args[2]), 1)

                ok_30, msg_30 = await planner_service.generate_quiz("net-big-30", path, quantity=30)
                self.assertTrue(ok_30, msg_30)
                questions = save_quiz.await_args.args[2]
                self.assertEqual(len(questions), 30)
                page_numbers = [q["source"]["number"] for q in questions]
                self.assertIn(40, page_numbers, "Late-page concept beyond first 30 candidates must be represented")
                self.assertEqual(save_quiz.await_args.kwargs["requested_count"], 30)
                self.assertEqual(save_quiz.await_args.kwargs["coverage"]["readable_units"], 40)
                self.assertEqual(save_quiz.await_args.kwargs["coverage"]["total_pages"], 40)
                llm.assert_not_called()

    async def test_excludes_aliases_and_deduplicates_repeated_facts(self):
        lesson = (
            b"Glossary\n"
            b"Jitter (Packet Delay Variation) is defined as the fluctuation in arrival timing between frames.\n"
            b"Packet Delay Variation is defined as the fluctuation in arrival timing between frames.\n"
            b"Jitter is defined as the fluctuation in arrival timing between frames.\n"
            b"Latency is defined as the elapsed interval before a host replies.\n"
            b"Throughput is defined as the volume of payload transferred per second.\n"
        )
        with patch(
            "core.services.planner_service.mongo_db.save_quiz",
            new_callable=AsyncMock,
            return_value=True,
        ) as save_quiz:
            success, message = await planner_service.generate_quiz("alias-test", lesson, quantity=10)

        self.assertTrue(success, message)
        questions = save_quiz.await_args.args[2]
        # Only 3 distinct concepts exist (Jitter/Packet Delay Variation, Latency, Throughput)
        self.assertEqual(len(questions), 3)
        self.assertIn("3 of 10 requested", message)
        for q in questions:
            labels = {c["label"].casefold() for c in q["choices"]}
            # Alias must never appear alongside Jitter as a distractor
            self.assertFalse({"jitter", "packet delay variation"}.issubset(labels))

    async def test_material_with_too_few_plausible_choices_returns_zero_without_saving(self):
        sparse = (
            b"Latency is defined as the elapsed interval before a host replies.\n"
            b"Throughput is defined as the volume of payload transferred per second.\n"
        )
        with patch(
            "core.services.planner_service.mongo_db.save_quiz",
            new_callable=AsyncMock,
        ) as save_quiz:
            success, message = await planner_service.generate_quiz("too-few", sparse, quantity=5)

        self.assertFalse(success)
        self.assertIn("Choose another source", message)
        save_quiz.assert_not_awaited()

    async def test_excludes_document_structural_labels_like_figure_and_chapter(self):
        lesson = (
            b"Figure 2-4: Variables are like boxes that hold values in memory.\n"
            b"Chapter 4: Guess the Number game walk-through and examples.\n"
            b"Table 2-1: Summary of arithmetic operators in Python.\n"
            b"Latency is defined as the elapsed interval before a host replies.\n"
            b"Throughput is defined as the volume of payload transferred per second.\n"
            b"Jitter is defined as the fluctuation in arrival timing between frames.\n"
        )
        with patch(
            "core.services.planner_service.mongo_db.save_quiz",
            new_callable=AsyncMock,
            return_value=True,
        ) as save_quiz:
            success, message = await planner_service.generate_quiz("no-struct", lesson, quantity=10)

        self.assertTrue(success, message)
        questions = save_quiz.await_args.args[2]
        all_labels = {c["label"] for q in questions for c in q["choices"]}
        self.assertFalse(any(lbl.startswith(("Figure", "Chapter", "Table")) for lbl in all_labels), all_labels)

    async def test_falls_back_to_term_to_definition_when_term_lengths_differ_widely(self):
        lesson = (
            b"Distributed Systems\n"
            b"RPC is defined as a mechanism that invokes a procedure on a remote server over a network.\n"
            b"Asynchronous Replicated Consensus Protocol is defined as a method that coordinates agreement across nodes.\n"
            b"Vector Clock is defined as a counter structure that tracks causal ordering between distributed events.\n"
        )
        with patch(
            "core.services.planner_service.mongo_db.save_quiz",
            new_callable=AsyncMock,
            return_value=True,
        ) as save_quiz:
            success, message = await planner_service.generate_quiz("fallback-def", lesson, quantity=3)

        self.assertTrue(success, message)
        questions = save_quiz.await_args.args[2]
        self.assertEqual(len(questions), 3)
        self.assertTrue(
            any(q["prompt"].startswith("Which statement best defines ") for q in questions),
            [q["prompt"] for q in questions],
        )

    async def test_cancel_before_save_leaves_existing_quiz_intact(self):
        lesson = (
            b"Latency is defined as the elapsed interval before a host replies.\n"
            b"Throughput is defined as the volume of payload transferred per second.\n"
            b"Jitter is defined as the fluctuation in arrival timing between frames.\n"
        )
        cancelled = Event()

        def on_status(msg: str):
            if msg.startswith("Saving"):
                cancelled.set()

        with patch("core.services.planner_service.mongo_db.save_quiz", new_callable=AsyncMock) as save_quiz:
            success, message = await planner_service.generate_quiz(
                "cancel-quiz", lesson, quantity=2, cancel_event=cancelled, on_status=on_status
            )

        self.assertFalse(success)
        self.assertIn("cancelled", message.lower())
        save_quiz.assert_not_awaited()


class TestQuizPersistenceAndConcurrency(unittest.IsolatedAsyncioTestCase):
    async def test_flashcards_and_quiz_coexist_and_regenerate_independently(self):
        repo = PlannerRepository()
        repo.set_db(_FakeDB())

        # 1. Save flashcards first (legacy / flashcard-only topic)
        cards_v1 = [{"q": "Define Latency.", "a": "Elapsed time."}]
        self.assertTrue(await repo.save_deck("t1", "net.pdf", cards_v1, coverage={"readable_units": 3}))
        doc = await repo.get_deck("t1")
        self.assertEqual(doc["cards"], cards_v1)
        self.assertNotIn("quiz", doc)

        # 2. Save quiz -> preserves flashcards
        quiz_v1 = [{"id": "q1", "prompt": "P1?", "choices": [], "correct_choice_id": "c1", "source": {}}]
        self.assertTrue(
            await repo.save_quiz("t1", "net.pdf", quiz_v1, requested_count=5, coverage={"readable_units": 3})
        )
        doc = await repo.get_deck("t1")
        self.assertEqual(doc["cards"], cards_v1)
        self.assertEqual(doc["quiz"]["questions"], quiz_v1)
        self.assertEqual(doc["quiz"]["requested_count"], 5)

        # 3. Regenerate flashcards -> preserves quiz
        cards_v2 = [{"q": "Define Jitter.", "a": "Delay variation."}]
        self.assertTrue(await repo.save_deck("t1", "net2.pdf", cards_v2, coverage={"readable_units": 5}))
        doc = await repo.get_deck("t1")
        self.assertEqual(doc["cards"], cards_v2)
        self.assertEqual(doc["quiz"]["questions"], quiz_v1)

        # 4. Regenerate quiz -> preserves flashcards
        quiz_v2 = [{"id": "q1", "prompt": "P2?", "choices": [], "correct_choice_id": "c2", "source": {}}]
        self.assertTrue(
            await repo.save_quiz(
                "t1", "net3.pdf", quiz_v2, requested_count=10, coverage={"readable_units": 8}, source_book_id="book-9"
            )
        )
        doc = await repo.get_deck("t1")
        self.assertEqual(doc["cards"], cards_v2)
        self.assertEqual(doc["quiz"]["questions"], quiz_v2)
        self.assertEqual(doc["quiz"]["source_book_id"], "book-9")

        # 4b. Record quiz score atomically without touching cards or questions
        self.assertTrue(await repo.record_quiz_score("t1", 8, 10))
        doc = await repo.get_deck("t1")
        self.assertEqual(doc["cards"], cards_v2)
        self.assertEqual(doc["quiz"]["questions"], quiz_v2)
        self.assertEqual(doc["quiz"]["last_score"]["correct"], 8)
        self.assertEqual(doc["quiz"]["last_score"]["total"], 10)
        self.assertEqual(doc["quiz"]["last_score"]["percent"], 80)

        # 5. Delete task cleans up both
        self.assertTrue(await repo.delete_task("t1"))
        self.assertIsNone(await repo.get_deck("t1"))

    async def test_concurrent_first_saves_preserve_both_flashcards_and_quiz(self):
        repo = PlannerRepository()
        repo.set_db(_FakeDB(simulate_race=True))

        cards = [{"q": "Define Latency.", "a": "Delay."}]
        questions = [{"id": "q1", "prompt": "Which?", "choices": [], "correct_choice_id": "c1", "source": {}}]

        res_cards, res_quiz = await asyncio.gather(
            repo.save_deck("race-topic", "net.pdf", cards, coverage={"readable_units": 2}),
            repo.save_quiz("race-topic", "net.pdf", questions, requested_count=5, coverage={"readable_units": 2}),
        )
        self.assertTrue(res_cards)
        self.assertTrue(res_quiz)
        doc = await repo.get_deck("race-topic")
        self.assertEqual(doc["cards"], cards)
        self.assertEqual(doc["quiz"]["questions"], questions)


class TestQuizAttemptEngine(unittest.TestCase):
    def _sample_quiz(self):
        return {
            "source_file": "networks.pdf",
            "requested_count": 2,
            "coverage": {"readable_units": 4, "total_pages": 4},
            "questions": [
                {
                    "id": "q1",
                    "prompt": "Which metric measures delay variation?",
                    "choices": [
                        {"id": "c1", "label": "Throughput"},
                        {"id": "c2", "label": "Jitter"},
                        {"id": "c3", "label": "Latency"},
                    ],
                    "correct_choice_id": "c2",
                    "source": {"kind": "page", "number": 8, "excerpt": "Jitter is delay variation.", "ocr": False},
                },
                {
                    "id": "q2",
                    "prompt": "Which metric measures request-to-response delay?",
                    "choices": [
                        {"id": "c1", "label": "Throughput"},
                        {"id": "c2", "label": "Jitter"},
                        {"id": "c3", "label": "Latency"},
                    ],
                    "correct_choice_id": "c3",
                    "source": {"kind": "page", "number": 9, "excerpt": "Latency is response delay.", "ocr": False},
                },
            ],
        }

    def test_attempt_hides_answer_until_submit_blocks_stale_double_invalid_and_reviews_missed(self):
        quiz = self._sample_quiz()
        attempt = QuizAttempt.start(quiz, rng=random.Random(42))

        q1 = attempt.current_question()
        self.assertEqual(q1["id"], "q1")
        self.assertNotIn("correct_choice_id", q1)
        self.assertNotIn("feedback", q1)
        initial_order = [c["id"] for c in q1["choices"]]

        # Invalid choice rejected
        self.assertFalse(attempt.submit_answer("q1", "c99")["accepted"])
        # Stale/future question rejected
        self.assertFalse(attempt.submit_answer("q2", "c3")["accepted"])
        self.assertEqual(attempt.score(), (0, 2))

        # Valid wrong answer on q1
        fb1 = attempt.submit_answer("q1", "c1")
        self.assertTrue(fb1["accepted"])
        self.assertFalse(fb1["is_correct"])
        self.assertEqual(fb1["correct_choice_id"], "c2")
        self.assertEqual(fb1["source"]["number"], 8)

        # Double submission rejected; score unchanged; choice order preserved
        self.assertFalse(attempt.submit_answer("q1", "c2")["accepted"])
        self.assertEqual([c["id"] for c in attempt.current_question()["choices"]], initial_order)
        self.assertEqual(attempt.score(), (0, 2))

        # Advance to q2
        self.assertTrue(attempt.advance())
        # Stale event for q1 rejected
        self.assertFalse(attempt.submit_answer("q1", "c2")["accepted"])

        # Go back to q1 -> locked answer and feedback remain intact, cannot re-submit
        self.assertTrue(attempt.previous())
        revisited = attempt.current_question()
        self.assertEqual(revisited["id"], "q1")
        self.assertEqual(revisited["submitted_choice_id"], "c1")
        self.assertFalse(revisited["feedback"]["is_correct"])
        self.assertFalse(attempt.submit_answer("q1", "c2")["accepted"])
        self.assertFalse(attempt.previous())  # Already at first question
        self.assertTrue(attempt.advance())    # Return forward to q2

        # Correct answer on q2
        fb2 = attempt.submit_answer("q2", "c3")
        self.assertTrue(fb2["accepted"])
        self.assertTrue(fb2["is_correct"])
        self.assertTrue(fb2["is_last"])
        self.assertFalse(attempt.advance())
        self.assertTrue(attempt.completed)
        self.assertEqual(attempt.score(), (1, 2))

        missed = attempt.missed_questions()
        self.assertEqual(len(missed), 1)
        self.assertEqual(missed[0]["selected_label"], "Throughput")
        self.assertEqual(missed[0]["correct_label"], "Jitter")
        self.assertEqual(missed[0]["location"], "Page 8")

        # Independent attempt (second tab or retry) starts cleanly
        attempt2 = QuizAttempt.start(quiz, rng=random.Random(7))
        self.assertEqual(attempt2.score(), (0, 2))
        self.assertFalse(attempt2.completed)

        # Jumper & question_statuses & start_missed_only
        missed_only = attempt.start_missed_only(rng=random.Random(9))
        self.assertIsNotNone(missed_only)
        self.assertTrue(missed_only.is_missed_only)
        self.assertEqual(missed_only.total_questions, 1)
        self.assertEqual(missed_only.current_question()["id"], "q1")

        # Jumper only allows answered + active frontier
        attempt3 = QuizAttempt.start(quiz, rng=random.Random(5))
        self.assertFalse(attempt3.jump_to(1))  # Not answered Q1 yet
        self.assertEqual(attempt3.question_statuses()[0]["state"], "current")
        self.assertEqual(attempt3.question_statuses()[1]["state"], "upcoming")
        attempt3.submit_answer("q1", "c2")
        self.assertTrue(attempt3.jump_to(1))   # Frontier reachable now
        self.assertTrue(attempt3.jump_to(0))   # Back to answered Q1
        self.assertEqual(attempt3.question_statuses()[0]["state"], "correct")


class TestDedicatedStudyRoutesAndHelpers(unittest.TestCase):
    def test_safe_next_path_allows_dedicated_planner_study_routes(self):
        from core.auth.entry_gate import safe_next_path

        self.assertEqual(safe_next_path("/planner/multiple-choice"), "/planner/multiple-choice")
        self.assertEqual(safe_next_path("/planner/flashcards"), "/planner/flashcards")
        self.assertEqual(
            safe_next_path("/planner/multiple-choice?topic=abc-123"),
            "/planner/multiple-choice?topic=abc-123",
        )
        self.assertEqual(
            safe_next_path("/planner/flashcards?topic=abc-123"),
            "/planner/flashcards?topic=abc-123",
        )
        self.assertEqual(safe_next_path("//evil.example/planner/flashcards"), "/")

    def test_suggest_topic_title_cleans_book_titles_and_filenames(self):
        from ui.pages.planner import _suggest_topic_title

        self.assertEqual(_suggest_topic_title("Networking Metrics Lesson [PDF]"), "Networking Metrics Lesson")
        self.assertEqual(_suggest_topic_title("chapter_4-networks.docx"), "chapter 4 networks")
        self.assertEqual(_suggest_topic_title(""), "New Study Topic")


if __name__ == "__main__":
    unittest.main()
