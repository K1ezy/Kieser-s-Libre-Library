"""Dedicated Practice Quiz controller component for Libre-Library Study Planner."""

from __future__ import annotations

import json
from typing import Any, Callable, Optional

from nicegui import ui

from components.practice_quiz_views import (
    render_empty_view,
    render_question_view,
    render_ready_view,
    render_results_view,
)
from core.services.quiz_attempt import QuizAttempt

PRACTICE_QUIZ_CSS = """
<style id="libre-practice-quiz-css">
.quiz-focus-target:focus,
.quiz-radio-row:focus-visible,
.quiz-action-btn:focus-visible {
    outline: 2px solid #4f46e5 !important;
    outline-offset: 2px !important;
}
.quiz-radio-row {
    min-height: 44px;
    width: 100%;
    overflow-wrap: anywhere;
    word-break: break-word;
}
.quiz-wrap {
    overflow-wrap: anywhere;
    word-break: break-word;
}
@media (prefers-reduced-motion: reduce) {
    .quiz-animated,
    .quiz-radio-row,
    .quiz-action-btn {
        transition: none !important;
        animation: none !important;
    }
}
</style>
"""


def _focus_element_by_id(dom_id: str, client: Any = None) -> None:
    """Move focus cleanly to a heading or control after render without relying on a deleted child slot."""
    code = f"""
        requestAnimationFrame(() => {{
            const el = document.getElementById({json.dumps(dom_id)});
            if (el) {{
                el.focus({{ preventScroll: false }});
            }}
        }});
        """
    try:
        if client is not None:
            client.run_javascript(code)
        else:
            ui.run_javascript(code)
    except Exception:
        pass


class PracticeQuizView(ui.element):
    """Self-contained Practice Quiz state controller: Ready, Answering, Feedback, Results, and Review."""

    def __init__(
        self,
        quiz: dict[str, Any],
        *,
        attempt: Optional[QuizAttempt] = None,
        on_attempt_change: Optional[Callable[[Optional[QuizAttempt]], None]] = None,
        on_attempt_complete: Optional[Callable[[int, int, bool], Any]] = None,
        on_generate_new: Optional[Callable[[], Any]] = None,
        on_cross_mode: Optional[Callable[[], Any]] = None,
    ):
        super().__init__("div")
        self.quiz = quiz
        self.attempt: Optional[QuizAttempt] = attempt
        self.on_attempt_change = on_attempt_change
        self.on_attempt_complete = on_attempt_complete
        self.on_generate_new = on_generate_new
        self.on_cross_mode = on_cross_mode
        self.selected_choice_id: Optional[str] = None
        self.show_missed_review: bool = False
        self._live_region: Optional[ui.element] = None
        self._radio_rows: dict[str, ui.element] = {}
        self._check_btn: Optional[ui.button] = None
        self._uid = f"quiz-{id(self)}"
        self._keyboard = ui.keyboard(on_key=self._handle_shortcut, ignore=["input", "select", "button", "textarea"])

        self.classes("w-full max-w-2xl mx-auto flex flex-col gap-4 pb-6")
        ui.add_head_html(PRACTICE_QUIZ_CSS, shared=True)

        with self:
            self._live_region = ui.element("div").props(
                f'id="{self._uid}-live" role="status" aria-live="polite" aria-atomic="true"'
            ).classes("sr-only")
            self._body = ui.column().classes("w-full gap-4")

        self.render(move_focus=False)

    def deactivate(self) -> None:
        try:
            self._keyboard.active = False
        except Exception:
            pass

    def _reader_url_for_source(self, source: Optional[dict[str, Any]]) -> Optional[str]:
        book_id = self.quiz.get("source_book_id")
        if not book_id or not isinstance(source, dict):
            return None
        page_num = source.get("number")
        if isinstance(page_num, int) and page_num >= 1:
            return f"/read/{book_id}?page={page_num}"
        return f"/read/{book_id}"

    def _handle_shortcut(self, e: Any) -> None:
        try:
            if getattr(self, "is_deleted", False) or self.attempt is None or self.attempt.completed:
                return
            if not e.action.keydown or e.action.repeat:
                return
            q = self.attempt.current_question()
            if not q:
                return
            key = e.key.name if hasattr(e.key, "name") else str(e.key)
            choices = q["choices"]
            is_locked = q.get("feedback") is not None
            if not is_locked and key in ("1", "2", "3"):
                idx = int(key) - 1
                if 0 <= idx < len(choices):
                    self._select_choice(q["id"], choices[idx]["id"], choices, focus_row=False)
            elif key == "Enter":
                if not is_locked and self.selected_choice_id:
                    self._submit_current(q["id"])
                elif is_locked:
                    self._next_step()
        except Exception:
            pass

    def _announce(self, text: str) -> None:
        if self._live_region is not None:
            self._live_region.clear()
            with self._live_region:
                ui.label(text)

    def _set_attempt(self, attempt: Optional[QuizAttempt]) -> None:
        self.attempt = attempt
        if self.on_attempt_change:
            self.on_attempt_change(attempt)

    def start_new_attempt(self) -> None:
        self.selected_choice_id = None
        self.show_missed_review = False
        self._set_attempt(QuizAttempt.start(self.quiz))
        self._announce("Practice quiz started.")
        self.render(move_focus=True)

    def start_missed_only_attempt(self) -> None:
        if self.attempt is None:
            return
        missed_attempt = self.attempt.start_missed_only()
        if missed_attempt is None:
            return
        self.selected_choice_id = None
        self.show_missed_review = False
        self._set_attempt(missed_attempt)
        self._announce(f"Practicing {missed_attempt.total_questions} missed questions.")
        self.render(move_focus=True)

    def _jump_to_question(self, index: int) -> None:
        if self.attempt is not None and self.attempt.jump_to(index):
            self.selected_choice_id = None
            self.render(move_focus=True)

    def resume_attempt(self) -> None:
        if self.attempt is None or self.attempt.completed:
            self.start_new_attempt()
            return
        self.selected_choice_id = None
        self.render(move_focus=True)

    def render(self, *, move_focus: bool = False) -> None:
        self._body.clear()
        self._radio_rows.clear()
        self._check_btn = None

        questions = self.quiz.get("questions") or []
        if not questions:
            with self._body:
                render_empty_view(self)
            return

        focus_id: Optional[str] = None
        with self._body:
            if self.attempt is None:
                focus_id = render_ready_view(self)
            elif self.attempt.completed:
                focus_id = render_results_view(self)
            else:
                q = self.attempt.current_question()
                if q is None:
                    self.attempt.completed = True
                    focus_id = render_results_view(self)
                else:
                    focus_id = render_question_view(self, q)

        if move_focus and focus_id:
            _focus_element_by_id(focus_id, client=self.client)

    def _select_choice(self, qid: str, choice_id: str, choices: list[dict[str, str]], *, focus_row: bool) -> None:
        if self.attempt is None or self.attempt.completed:
            return
        q = self.attempt.current_question()
        if not q or q["id"] != qid or q.get("feedback") is not None:
            return
        self.selected_choice_id = choice_id
        self.render(move_focus=False)
        if focus_row:
            _focus_element_by_id(f"{self._uid}-choice-{qid}-{choice_id}", client=self.client)

    def _submit_current(self, qid: str) -> None:
        if self.attempt is None or not self.selected_choice_id:
            return
        result = self.attempt.submit_answer(qid, self.selected_choice_id)
        if not result.get("accepted"):
            return
        verdict = "Correct." if result["is_correct"] else f"Incorrect. Correct answer: {result['correct_label']}."
        self._announce(verdict)
        self.render(move_focus=False)

    def _prev_step(self) -> None:
        if self.attempt is not None and self.attempt.previous():
            self.selected_choice_id = None
            self.render(move_focus=True)

    def _next_step(self) -> None:
        if self.attempt is None:
            return
        has_next = self.attempt.advance()
        self.selected_choice_id = None
        if not has_next:
            correct, total = self.attempt.score()
            self._announce(f"Quiz finished. {correct} of {total} correct.")
            if self.on_attempt_complete:
                self.on_attempt_complete(correct, total, self.attempt.is_missed_only)
        self.render(move_focus=True)

    def _toggle_missed_review(self) -> None:
        self.show_missed_review = not self.show_missed_review
        self.render(move_focus=False)
