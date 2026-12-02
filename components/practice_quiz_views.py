"""Stateless view renderers for PracticeQuizView (Empty, Ready, Question/Feedback, Results)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nicegui import ui

from core.services.quiz_attempt import format_quiz_coverage

if TYPE_CHECKING:
    from components.practice_quiz import PracticeQuizView


def render_empty_view(view: "PracticeQuizView") -> None:
    with ui.card().classes(
        "w-full p-6 rounded-2xl bg-white border border-slate-200/90 shadow-xs text-center items-center gap-3"
    ):
        ui.icon("quiz", size="3rem").classes("text-slate-600")
        ui.label("No practice quiz questions saved yet.").classes("text-base font-bold text-slate-800")
        if view.on_generate_new:
            ui.button("Generate new quiz", icon="auto_awesome", on_click=view.on_generate_new).props(
                "unelevated rounded-xl color=indigo size=md"
            ).classes("font-bold quiz-action-btn")


def render_ready_view(view: "PracticeQuizView") -> str:
    questions = view.quiz.get("questions") or []
    actual = len(questions)
    requested = view.quiz.get("requested_count")
    source_file = view.quiz.get("source_file") or "Selected document"
    coverage_text = format_quiz_coverage(view.quiz)
    heading_id = f"{view._uid}-ready-heading"

    with ui.card().classes(
        "w-full p-5 sm:p-7 rounded-2xl bg-white border border-slate-200/90 shadow-sm flex flex-col gap-5"
    ):
        with ui.row().classes("items-start gap-3 w-full flex-nowrap"):
            with ui.element("div").classes(
                "p-2.5 rounded-xl bg-indigo-50 border border-indigo-100 shrink-0 flex items-center justify-center"
            ):
                ui.icon("quiz", size="md").classes("text-indigo-600")
            with ui.column().classes("gap-1 min-w-0 flex-1"):
                ui.label("Practice Quiz Ready").props(f'id="{heading_id}" tabindex="-1"').classes(
                    "text-lg sm:text-xl font-black text-slate-900 tracking-tight quiz-focus-target quiz-wrap"
                )
                ui.label(coverage_text).classes("text-xs sm:text-sm font-semibold text-indigo-700 quiz-wrap")
                ui.label(f"Source: {source_file}").classes("text-xs text-slate-600 quiz-wrap")

        if requested and actual < requested:
            with ui.row().props('role="note" data-testid="quiz-partial-caution"').classes(
                "w-full items-start gap-2 p-3 rounded-xl bg-amber-50 border border-amber-200/80 flex-nowrap"
            ):
                ui.icon("info", size="xs").classes("text-amber-700 mt-0.5 shrink-0")
                ui.label(
                    f"Generated {actual} of {requested} requested questions. Only {actual} distinct concepts "
                    "in this document had enough clear source evidence and two unambiguous wrong choices."
                ).classes("text-xs text-amber-900 leading-relaxed quiz-wrap")

        last_score = view.quiz.get("last_score")
        if isinstance(last_score, dict) and last_score.get("total"):
            with ui.row().props('data-testid="quiz-ready-last-score"').classes(
                "items-center gap-2 px-3 py-1.5 rounded-xl bg-emerald-50 border border-emerald-200/80 w-fit"
            ):
                ui.icon("history", size="xs").classes("text-emerald-700")
                ui.label(
                    f"Last score: {last_score['correct']} of {last_score['total']} ({last_score.get('percent', 0)}%)"
                ).classes("text-xs font-bold text-emerald-900")

        ui.label(
            "Untimed practice with immediate source-backed feedback after each answer. "
            "Choices are shuffled each time you start. Tip: press 1–3 to choose and Enter to continue."
        ).classes("text-xs sm:text-sm text-slate-600 leading-relaxed quiz-wrap")

        with ui.row().classes("w-full items-center gap-3 flex-wrap pt-1"):
            ui.button(
                "Start quiz", icon="play_arrow", on_click=view.start_new_attempt
            ).props('unelevated rounded-xl color=indigo size=md data-testid="quiz-start-btn"').classes(
                "font-bold px-6 min-h-[44px] shadow-sm quiz-action-btn"
            )
            if view.on_generate_new:
                ui.button(
                    "Generate new quiz", icon="refresh", on_click=view.on_generate_new
                ).props('outline rounded-xl color=grey-8 size=md data-testid="quiz-regenerate-btn"').classes(
                    "font-semibold px-4 min-h-[44px] quiz-action-btn"
                )
            if view.on_cross_mode:
                ui.button(
                    "Generate Flashcards from same book", icon="style", on_click=view.on_cross_mode
                ).props('flat rounded-xl color=indigo size=md data-testid="quiz-cross-mode-btn"').classes(
                    "font-semibold px-3 min-h-[44px] quiz-action-btn"
                )

    return heading_id


def render_question_view(view: "PracticeQuizView", q: dict[str, Any]) -> str:
    assert view.attempt is not None
    qid, number, total = q["id"], q["number"], q["total"]
    choices = q["choices"]
    feedback = q.get("feedback")
    is_locked = feedback is not None

    if is_locked:
        view.selected_choice_id = feedback["selected_choice_id"]
    elif view.selected_choice_id not in {c["id"] for c in choices}:
        view.selected_choice_id = None

    heading_id = f"{view._uid}-q-heading-{qid}"
    prompt_id = f"{view._uid}-q-prompt-{qid}"

    # Progress bar & jumper pills
    with ui.column().classes("w-full gap-1.5"):
        with ui.row().classes("w-full justify-between items-center text-xs font-bold text-slate-600"):
            ui.label(f"Question {number} of {total}").props(
                f'id="{heading_id}" tabindex="-1" data-testid="quiz-progress-heading"'
            ).classes("text-sm sm:text-base font-extrabold text-slate-900 quiz-focus-target")
            correct_so_far, _ = view.attempt.score()
            if view.attempt.answered_count:
                ui.label(f"{correct_so_far} correct so far").classes("text-xs font-semibold text-indigo-700")

        ui.linear_progress(value=number / max(total, 1)).props(
            'rounded color=indigo size=6px track-color=grey-3 aria-hidden="true"'
        ).classes("w-full")

        if total > 1:
            with ui.row().props('role="navigation" aria-label="Question navigator" data-testid="quiz-jumper"').classes(
                "w-full items-center gap-1.5 flex-wrap pt-1"
            ):
                for st in view.attempt.question_statuses():
                    s_idx, s_num, state = st["index"], st["number"], st["state"]
                    is_curr, reachable = st["is_current"], st["reachable"]
                    if state == "correct":
                        pill_cls, state_desc = "bg-emerald-100 text-emerald-900 border-emerald-400", "Correct"
                    elif state == "incorrect":
                        pill_cls, state_desc = "bg-rose-100 text-rose-900 border-rose-400", "Incorrect"
                    elif is_curr:
                        pill_cls, state_desc = "bg-indigo-600 text-white border-indigo-600", "Current"
                    else:
                        pill_cls, state_desc = "bg-slate-100 text-slate-600 border-slate-200 opacity-60", "Not answered yet"
                    ring = " ring-2 ring-indigo-500 ring-offset-1" if is_curr else ""

                    def make_jump(target_idx: int):
                        return lambda: view._jump_to_question(target_idx)

                    btn = ui.button(str(s_num), on_click=make_jump(s_idx)).props(
                        f'flat dense size=sm aria-label="Question {s_num} ({state_desc})" data-testid="quiz-jump-{s_num}"'
                    ).classes(f"min-w-[32px] h-8 px-2 rounded-lg border text-xs font-bold {pill_cls}{ring}")
                    if not reachable:
                        btn.disable()

    # Question card
    with ui.card().classes(
        "w-full p-4 sm:p-6 rounded-2xl bg-white border border-slate-200/90 shadow-sm flex flex-col gap-4"
    ):
        ui.label(q["prompt"]).props(f'id="{prompt_id}" data-testid="quiz-question-prompt"').classes(
            "text-base sm:text-lg font-bold text-slate-900 leading-snug quiz-wrap"
        )

        with ui.column().props(
            f'role="radiogroup" aria-labelledby="{prompt_id}" data-testid="quiz-radiogroup"'
        ).classes("w-full gap-2.5"):
            for idx, choice in enumerate(choices):
                cid, label = choice["id"], choice["label"]
                is_selected = view.selected_choice_id == cid
                is_correct_choice = is_locked and cid == feedback["correct_choice_id"]
                is_wrong_selected = is_locked and is_selected and not feedback["is_correct"]

                if is_correct_choice:
                    row_cls = "border-2 border-emerald-600 bg-emerald-50/90 text-slate-900"
                elif is_wrong_selected:
                    row_cls = "border-2 border-rose-600 bg-rose-50/90 text-slate-900"
                elif is_selected:
                    row_cls = "border-2 border-indigo-600 bg-indigo-50/80 text-slate-900 cursor-pointer"
                else:
                    row_cls = (
                        "border border-slate-300 bg-white text-slate-800 "
                        + ("opacity-75" if is_locked else "hover:border-indigo-400 hover:bg-slate-50 cursor-pointer")
                    )

                tabindex = "-1" if is_locked else ("0" if (is_selected or (view.selected_choice_id is None and idx == 0)) else "-1")
                row = ui.element("div").props(
                    f'id="{view._uid}-choice-{qid}-{cid}" role="radio" '
                    f'aria-checked="{"true" if is_selected else "false"}" '
                    f'aria-disabled="{"true" if is_locked else "false"}" tabindex="{tabindex}" '
                    f'data-testid="quiz-choice-{cid}"'
                ).classes(f"quiz-radio-row flex flex-row items-center justify-between gap-3 px-4 py-3 rounded-xl {row_cls}")
                view._radio_rows[cid] = row

                with row:
                    with ui.row().classes("items-center gap-3 flex-1 min-w-0 flex-nowrap"):
                        if is_correct_choice:
                            ui.icon("check_circle", size="sm").classes("text-emerald-700 shrink-0")
                        elif is_wrong_selected:
                            ui.icon("cancel", size="sm").classes("text-rose-700 shrink-0")
                        elif is_selected:
                            ui.icon("radio_button_checked", size="sm").classes("text-indigo-600 shrink-0")
                        else:
                            ui.icon("radio_button_unchecked", size="sm").classes("text-slate-600 shrink-0")
                        ui.label(label).classes("text-sm sm:text-base font-medium leading-snug quiz-wrap flex-1")

                    if is_correct_choice and is_selected:
                        ui.label("Your answer · Correct").classes(
                            "text-xs font-bold text-emerald-800 bg-emerald-100 px-2 py-0.5 rounded-md shrink-0"
                        )
                    elif is_correct_choice:
                        ui.label("Correct answer").classes(
                            "text-xs font-bold text-emerald-800 bg-emerald-100 px-2 py-0.5 rounded-md shrink-0"
                        )
                    elif is_wrong_selected:
                        ui.label("Your answer").classes(
                            "text-xs font-bold text-rose-800 bg-rose-100 px-2 py-0.5 rounded-md shrink-0"
                        )

                if not is_locked:
                    row.on("click", lambda _e, c_id=cid: view._select_choice(qid, c_id, choices, focus_row=False))
                    for key_ev, delta in (("keydown.down.prevent", 1), ("keydown.right.prevent", 1),
                                          ("keydown.up.prevent", -1), ("keydown.left.prevent", -1)):
                        row.on(
                            key_ev,
                            lambda _e, c_idx=idx, d=delta: view._select_choice(
                                qid, choices[(c_idx + d) % len(choices)]["id"], choices, focus_row=True
                            ),
                        )
                    row.on("keydown.space.prevent", lambda _e, c_id=cid: view._select_choice(qid, c_id, choices, focus_row=True))

        if is_locked:
            _render_feedback_panel(view, feedback)

        with ui.row().classes("w-full justify-between items-center gap-2 pt-2 flex-wrap"):
            if number > 1:
                ui.button("Previous", icon="arrow_back", on_click=view._prev_step).props(
                    'outline rounded-xl color=grey-8 size=md data-testid="quiz-prev-btn"'
                ).classes("font-semibold px-4 min-h-[44px] quiz-action-btn")
            else:
                ui.element("div")

            if not is_locked:
                view._check_btn = ui.button(
                    "Check answer", icon="check", on_click=lambda q_id=qid: view._submit_current(q_id)
                ).props('unelevated rounded-xl color=indigo size=md data-testid="quiz-check-btn"').classes(
                    "font-bold px-6 min-h-[44px] shadow-sm quiz-action-btn"
                )
                if not view.selected_choice_id:
                    view._check_btn.disable()
            else:
                next_label = "View results" if feedback["is_last"] else "Next question"
                next_icon = "emoji_events" if feedback["is_last"] else "arrow_forward"
                ui.button(next_label, icon=next_icon, on_click=view._next_step).props(
                    'unelevated rounded-xl color=indigo size=md data-testid="quiz-next-btn"'
                ).classes("font-bold px-6 min-h-[44px] shadow-sm quiz-action-btn")

    return heading_id


def _render_feedback_panel(view: "PracticeQuizView", feedback: dict[str, Any]) -> None:
    is_correct = feedback["is_correct"]
    panel_cls = (
        "w-full p-4 rounded-xl border flex flex-col gap-2 "
        + ("bg-emerald-50/80 border-emerald-200 text-emerald-950" if is_correct else "bg-rose-50/80 border-rose-200 text-rose-950")
    )
    with ui.column().props('data-testid="quiz-feedback-panel"').classes(panel_cls):
        with ui.row().classes("items-center gap-2"):
            ui.icon("check_circle" if is_correct else "error", size="sm").classes(
                "text-emerald-700" if is_correct else "text-rose-700"
            )
            ui.label("Correct" if is_correct else "Incorrect").props(
                'data-testid="quiz-feedback-verdict"'
            ).classes("text-sm sm:text-base font-extrabold")

        if not is_correct:
            ui.label(f"Correct answer: {feedback['correct_label']}").classes("text-xs sm:text-sm font-semibold quiz-wrap")

        excerpt = (feedback.get("source") or {}).get("excerpt") or ""
        location = feedback.get("location") or ""
        reader_url = view._reader_url_for_source(feedback.get("source"))
        if excerpt or location:
            with ui.column().classes(
                "w-full gap-1 pt-2 mt-1 border-t " + ("border-emerald-200/80" if is_correct else "border-rose-200/80")
            ):
                if location or reader_url:
                    with ui.row().classes("w-full items-center justify-between gap-2 flex-wrap"):
                        if location:
                            ui.label(f"Source: {location}").props('data-testid="quiz-feedback-location"').classes(
                                "text-xs font-bold uppercase tracking-wide text-slate-700"
                            )
                        if reader_url:
                            ui.button("Open in Reader", icon="menu_book").props(
                                f'flat dense rounded-lg color=indigo size=sm href="{reader_url}" data-testid="quiz-open-reader-btn"'
                            ).classes("text-xs font-bold px-2")
                if excerpt:
                    ui.label(f"“{excerpt}”").props('data-testid="quiz-feedback-excerpt"').classes(
                        "text-xs sm:text-sm text-slate-800 italic leading-relaxed quiz-wrap"
                    )


def render_results_view(view: "PracticeQuizView") -> str:
    assert view.attempt is not None
    correct, total = view.attempt.score()
    pct = round((correct / max(total, 1)) * 100)
    missed = view.attempt.missed_questions()
    heading_id = f"{view._uid}-results-heading"

    with ui.card().classes(
        "w-full p-5 sm:p-7 rounded-2xl bg-white border border-slate-200/90 shadow-sm flex flex-col gap-5"
    ):
        with ui.column().classes("w-full items-center text-center gap-2"):
            with ui.element("div").classes(
                "p-3 rounded-2xl bg-indigo-50 border border-indigo-100 flex items-center justify-center"
            ):
                ui.icon("emoji_events" if pct >= 70 else "school", size="2.2rem").classes("text-indigo-600")
            ui.label("Quiz Results").props(f'id="{heading_id}" tabindex="-1"').classes(
                "text-lg sm:text-xl font-black text-slate-900 quiz-focus-target"
            )
            ui.label(f"{correct} of {total} correct").props('data-testid="quiz-results-score"').classes(
                "text-2xl sm:text-3xl font-black text-indigo-700"
            )
            ui.label(f"{pct}% score").classes("text-xs sm:text-sm font-semibold text-slate-600")

        with ui.row().classes("w-full justify-center items-center gap-3 flex-wrap"):
            if missed:
                ui.button(
                    f"Practice missed only ({len(missed)})", icon="bolt", on_click=view.start_missed_only_attempt
                ).props('unelevated rounded-xl color=indigo size=md data-testid="quiz-retry-missed-btn"').classes(
                    "font-bold px-5 min-h-[44px] shadow-sm quiz-action-btn"
                )
            ui.button("Try again", icon="replay", on_click=view.start_new_attempt).props(
                f'{"outline" if missed else "unelevated"} rounded-xl color=indigo size=md data-testid="quiz-try-again-btn"'
            ).classes("font-bold px-5 min-h-[44px] shadow-sm quiz-action-btn")

            if missed:
                toggle_label = "Hide missed questions" if view.show_missed_review else f"Review missed questions ({len(missed)})"
                ui.button(toggle_label, icon="fact_check", on_click=view._toggle_missed_review).props(
                    'outline rounded-xl color=grey-8 size=md data-testid="quiz-review-missed-btn"'
                ).classes("font-bold px-4 min-h-[44px] quiz-action-btn")

            if view.on_generate_new:
                ui.button("Generate new quiz", icon="refresh", on_click=view.on_generate_new).props(
                    'flat rounded-xl color=grey-8 size=md data-testid="quiz-results-regenerate-btn"'
                ).classes("font-semibold px-4 min-h-[44px] quiz-action-btn")

            if view.on_cross_mode:
                ui.button("Generate Flashcards from same book", icon="style", on_click=view.on_cross_mode).props(
                    'flat rounded-xl color=indigo size=md data-testid="quiz-results-cross-mode-btn"'
                ).classes("font-semibold px-3 min-h-[44px] quiz-action-btn")

        if missed and view.show_missed_review:
            with ui.column().props('data-testid="quiz-missed-list"').classes(
                "w-full gap-3 pt-4 border-t border-slate-200"
            ):
                ui.label("Missed Questions").classes("text-sm font-extrabold text-slate-800")
                for item in missed:
                    with ui.card().classes(
                        "w-full p-4 rounded-xl bg-slate-50 border border-slate-200 shadow-none flex flex-col gap-2"
                    ):
                        ui.label(f"Q{item['number']}. {item['prompt']}").classes("text-sm font-bold text-slate-900 quiz-wrap")
                        ui.label(f"Your answer: {item['selected_label']}").classes("text-xs sm:text-sm font-semibold text-rose-700 quiz-wrap")
                        ui.label(f"Correct answer: {item['correct_label']}").classes("text-xs sm:text-sm font-semibold text-emerald-700 quiz-wrap")
                        excerpt = (item.get("source") or {}).get("excerpt") or ""
                        location = item.get("location") or ""
                        missed_reader_url = view._reader_url_for_source(item.get("source"))
                        if location or excerpt:
                            ui.label(
                                f"{location}: “{excerpt}”" if location and excerpt else (excerpt or location)
                            ).classes("text-xs text-slate-700 italic leading-relaxed quiz-wrap")
                        if missed_reader_url:
                            ui.button("Open in Reader", icon="menu_book").props(
                                f'flat dense rounded-lg color=indigo size=sm href="{missed_reader_url}"'
                            ).classes("text-xs font-bold w-fit px-2")

    return heading_id
