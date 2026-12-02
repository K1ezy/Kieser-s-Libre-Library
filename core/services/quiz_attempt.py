"""Server-side Practice Quiz attempt state and grading."""

from __future__ import annotations

import copy
import random
from typing import Any, Optional


def format_source_location(source: Optional[dict[str, Any]]) -> str:
    """Format a source citation dict into a human-readable location string."""
    if not isinstance(source, dict):
        return ""
    kind = str(source.get("kind") or "section")
    number = source.get("number")
    if kind == "document":
        location = "Document"
    else:
        label = "EPUB section" if kind == "chapter" else kind.capitalize()
        location = f"{label} {number}" if number is not None else label
    if source.get("ocr"):
        location += " (scanned text)"
    return location


def format_quiz_coverage(quiz: dict[str, Any]) -> str:
    """Build a concise summary of quiz question count and source coverage."""
    questions = quiz.get("questions") or []
    actual = len(questions)
    requested = quiz.get("requested_count")
    coverage = quiz.get("coverage") or {}

    sources = {
        (q["source"]["kind"], q["source"]["number"])
        for q in questions
        if isinstance(q.get("source"), dict)
    }
    readable = coverage.get("readable_units") or len(sources)
    unit_kind = coverage.get("unit_kind") or (next(iter(sources))[0] if sources else "section")
    unit_label = {"page": "pages", "slide": "slides"}.get(unit_kind, "sections")

    if requested and actual < requested:
        lead = f"{actual} of {requested} requested questions"
    else:
        lead = f"{actual} {'question' if actual == 1 else 'questions'}"

    parts = [lead]
    if sources and readable:
        parts.append(f"from {len(sources)} of {readable} readable {unit_label}")
    total_pages = coverage.get("total_pages", readable)
    if isinstance(total_pages, int) and isinstance(readable, int) and total_pages > readable:
        parts.append(f"{total_pages - readable} pages with insufficient readable text")
    return " · ".join(parts)


class QuizAttempt:
    """Per-client snapshotted quiz attempt with server-side grading."""

    def __init__(self, questions: list[dict[str, Any]], source_file: str = "", *, is_missed_only: bool = False):
        self.source_file = source_file
        self.is_missed_only = is_missed_only
        self._questions: list[dict[str, Any]] = questions
        self.current_index: int = 0
        self.answers: dict[str, str] = {}
        self.completed: bool = False

    @classmethod
    def start(cls, quiz: dict[str, Any], rng: Optional[random.Random] = None) -> "QuizAttempt":
        """Snapshot saved questions and shuffle each question's choices once."""
        shuffler = rng if rng is not None else random.Random()
        raw_questions = quiz.get("questions") or []
        snapshotted: list[dict[str, Any]] = []
        for q in raw_questions:
            q_copy = copy.deepcopy(q)
            choices = list(q_copy.get("choices") or [])
            shuffler.shuffle(choices)
            q_copy["choices"] = choices
            snapshotted.append(q_copy)
        return cls(snapshotted, source_file=str(quiz.get("source_file") or ""), is_missed_only=False)

    def start_missed_only(self, rng: Optional[random.Random] = None) -> Optional["QuizAttempt"]:
        """Start a focused retry attempt containing only the questions missed in this attempt."""
        missed_ids = {
            q["id"]
            for q in self._questions
            if q["id"] in self.answers and self.answers[q["id"]] != q["correct_choice_id"]
        }
        if not missed_ids:
            return None
        shuffler = rng if rng is not None else random.Random()
        snapshotted: list[dict[str, Any]] = []
        for q in self._questions:
            if q["id"] not in missed_ids:
                continue
            q_copy = copy.deepcopy(q)
            choices = list(q_copy.get("choices") or [])
            shuffler.shuffle(choices)
            q_copy["choices"] = choices
            snapshotted.append(q_copy)
        return QuizAttempt(snapshotted, source_file=self.source_file, is_missed_only=True)

    @property
    def total_questions(self) -> int:
        return len(self._questions)

    @property
    def answered_count(self) -> int:
        return len(self.answers)

    def current_question(self) -> Optional[dict[str, Any]]:
        """Return the active question without exposing the correct answer before submission."""
        if self.completed or not (0 <= self.current_index < len(self._questions)):
            return None
        q = self._questions[self.current_index]
        qid = q["id"]
        submitted_choice = self.answers.get(qid)
        payload: dict[str, Any] = {
            "id": qid,
            "index": self.current_index,
            "number": self.current_index + 1,
            "total": len(self._questions),
            "prompt": q["prompt"],
            "choices": [{"id": c["id"], "label": c["label"]} for c in q["choices"]],
            "submitted_choice_id": submitted_choice,
        }
        if submitted_choice is not None:
            payload["feedback"] = self._build_feedback(q, submitted_choice)
        return payload

    def _build_feedback(self, question: dict[str, Any], submitted_choice_id: str) -> dict[str, Any]:
        correct_id = question["correct_choice_id"]
        label_by_id = {c["id"]: c["label"] for c in question["choices"]}
        return {
            "accepted": True,
            "is_correct": submitted_choice_id == correct_id,
            "selected_choice_id": submitted_choice_id,
            "selected_label": label_by_id.get(submitted_choice_id, ""),
            "correct_choice_id": correct_id,
            "correct_label": label_by_id.get(correct_id, ""),
            "source": copy.deepcopy(question.get("source") or {}),
            "location": format_source_location(question.get("source")),
            "is_last": self.current_index >= len(self._questions) - 1,
        }

    def submit_answer(self, question_id: str, choice_id: str) -> dict[str, Any]:
        """Grade a submission for the active question; reject stale, duplicate, or invalid events."""
        if self.completed or not (0 <= self.current_index < len(self._questions)):
            return {"accepted": False, "reason": "attempt_completed"}

        q = self._questions[self.current_index]
        if question_id != q["id"]:
            return {"accepted": False, "reason": "stale_question"}
        if question_id in self.answers:
            return {"accepted": False, "reason": "already_answered"}

        valid_ids = {c["id"] for c in q["choices"]}
        if choice_id not in valid_ids:
            return {"accepted": False, "reason": "invalid_choice"}

        self.answers[question_id] = choice_id
        return self._build_feedback(q, choice_id)

    def previous(self) -> bool:
        """Move back to the previous answered question for review without altering answers or score."""
        if self.completed or self.current_index <= 0:
            return False
        self.current_index -= 1
        return True

    def max_reachable_index(self) -> int:
        """Highest question index the student can jump to (answered questions + active frontier)."""
        if not self._questions:
            return 0
        return min(len(self.answers), len(self._questions) - 1)

    def jump_to(self, index: int) -> bool:
        """Jump directly to any already-answered question or the current frontier question."""
        if self.completed or not isinstance(index, int):
            return False
        if not (0 <= index <= self.max_reachable_index()):
            return False
        self.current_index = index
        return True

    def question_statuses(self) -> list[dict[str, Any]]:
        """Return per-question status metadata for the progress jumper pills."""
        reachable = self.max_reachable_index()
        statuses: list[dict[str, Any]] = []
        for idx, q in enumerate(self._questions):
            qid = q["id"]
            ans = self.answers.get(qid)
            if ans is None:
                state = "current" if idx == self.current_index else "upcoming"
            elif ans == q["correct_choice_id"]:
                state = "correct"
            else:
                state = "incorrect"
            statuses.append({
                "index": idx,
                "number": idx + 1,
                "state": state,
                "is_current": idx == self.current_index,
                "reachable": idx <= reachable,
            })
        return statuses

    def advance(self) -> bool:
        """Advance to the next question or mark the attempt complete.

        Returns True if another question is active, False if results should be shown.
        """
        if self.completed or not (0 <= self.current_index < len(self._questions)):
            self.completed = True
            return False
        current_id = self._questions[self.current_index]["id"]
        if current_id not in self.answers:
            return True
        if self.current_index + 1 >= len(self._questions):
            self.completed = True
            return False
        self.current_index += 1
        return True

    def score(self) -> tuple[int, int]:
        """Derive (correct_count, total_questions) directly from submitted answers."""
        correct = sum(
            1
            for q in self._questions
            if self.answers.get(q["id"]) == q["correct_choice_id"]
        )
        return correct, len(self._questions)

    def missed_questions(self) -> list[dict[str, Any]]:
        """Return details for every answered question that was missed."""
        missed: list[dict[str, Any]] = []
        for idx, q in enumerate(self._questions, start=1):
            selected_id = self.answers.get(q["id"])
            if selected_id is None or selected_id == q["correct_choice_id"]:
                continue
            label_by_id = {c["id"]: c["label"] for c in q["choices"]}
            missed.append({
                "number": idx,
                "id": q["id"],
                "prompt": q["prompt"],
                "selected_label": label_by_id.get(selected_id, ""),
                "correct_label": label_by_id.get(q["correct_choice_id"], ""),
                "source": copy.deepcopy(q.get("source") or {}),
                "location": format_source_location(q.get("source")),
            })
        return missed
