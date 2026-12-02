# Implement offline Practice Quizzes in Libre-Library

You are the full-stack engineer and UI/UX designer working in the Libre-Library repository. Implement, test, and document two study modes in the existing Study Planner at `/planner`. In the study mode selector, show **Multiple Choice Q&A** first and **Flashcard** second. Use those exact labels. The new **Multiple Choice Q&A** mode lets students request **any whole number from 1 to 30 questions**, with **10** as the initial value. Each question has **three choices and one correct answer**. Keep quiz generation, answering, and scoring local. Use source extraction and deterministic rules to generate questions. The **Flashcard** mode opens the existing flashcard experience.

## 1. Inspect the workspace and start with one complete example

- Read the nearest `AGENTS.md` files if present, then `CONTRIBUTING.md` and `docs/FLASHCARD_GENERATION_RESEARCH.md`. Check `git status` and inspect the existing working diff before editing. The offline flashcard changes may be uncommitted. Build on them and preserve any existing user edits.
- Trace the live route and callers in `ui/pages/planner.py`, the generation flow in `core/services/planner_service.py`, candidate selection in `core/services/flashcard_extraction.py`, document parsing in `core/utils/text_extractor.py`, and storage in `core/database/repositories/planner_repository.py` and `core/database/mongo_manager.py`. Read `tests/test_planner_optimization.py` and the fixtures in `browser_checks/` for local conventions. The current quiz specification takes precedence over historical assumptions in the research note.
- Establish a baseline with the existing focused tests. Start with one failing test that turns a small lesson with three related concepts into one source-backed question. Make it pass through the planner service. Extend this to a saved quiz and a browser flow before expanding the test cases. Implement the change in the workspace and run the checks yourself.
- Apply the Matt Pocock approach by testing through the generation interface, repository, and user flow. Use the Karpathy guidelines to keep the diff tied to observable behavior. Apply Ponytail by reusing existing code and adding only the quiz-specific logic. Apply UI UX Pro Max to radio selection, focus, status feedback, and mobile layout. Use those principles directly if the corresponding skills are unavailable in your environment.

## 2. Build a single local generation pipeline

Use the repository's Python, NiceGUI/Quasar, MongoDB/Motor, and existing document parsers. Keep the dependency set as it is. Use the Python standard library for candidate processing and option ordering. Serve the feature through the existing NiceGUI page and its event handlers.

1. **Share the document work.** Reuse the library picker, upload handling, path resolution, worker thread, structured extraction, bounded OCR, cancellation, and temporary-file cleanup already used by flashcards. Run extraction once per generation job. Keep `generate_deck` and its existing callers working. Add a quiz entry point that shares the document flow. Keep CPU and file processing off the event loop and UI updates in the appropriate NiceGUI client context.
2. **Share source facts before rendering or limiting either format.** Refactor the existing candidate extraction just enough to expose the concept, definition or relation, source excerpt, and source location to both modes. Flashcards continue selecting and formatting cards through their current interface. The quiz builder uses the full candidate pool from the selected document, including material beyond the first 30 flashcard candidates. Keep the current flashcard ranking and output behavior covered by regression tests.
3. **Build quiz questions from strong evidence.** Start with term-to-definition or definition-to-term templates using explicit definitions. Add a factual question template only when the relation and answer category are clear in the source, such as a metric and what it measures. Use glossary entries or existing section context as ranking signals when those signals are available. Prefer self-contained passages and spread accepted questions across the document. Treat noisy OCR, incomplete sentences, code fragments, headings without facts, and diagram-only pages according to the text actually available.
4. **Choose plausible wrong answers from the same lesson.** Build a pool of comparable concepts from the same subsection or a clearly related group, such as networking metrics. Require two distinct alternatives of the same answer type. Exclude aliases, near-duplicates, options supported by the same definition, choices that overlap in meaning enough to create ambiguity, and obvious clues based on wording or length. Add filters for those detectable cases and skip items with uncertain matches. Keep one question per normalized concept, including inverse versions of the same fact. Diversify sets of options when the candidate pool allows it.
5. **Keep generation count and provenance honest.** Enforce the inclusive 1–30 range in both the form and the service. Reject blank, fractional, out-of-range, and boolean values at the service interface. Select at most the requested count after filtering. For partial results, keep the valid questions and report the requested and actual totals, along with how many readable pages or sections are represented. For zero results, explain the cause in plain language and show `Choose another source`. A cancelled, failed, or empty run leaves the previously saved quiz intact.

Example item shape for a document that explicitly distinguishes these terms:

> **Which network metric measures variation in packet delay?**
>
> - Choices — Throughput, Jitter, Latency
> - Correct answer — Jitter
> - Feedback after answering — the original lesson excerpt and its page number

Keep the example in tests or documentation. In production, populate question wording, choices, and evidence from the student's source. One plausible answer and two realistic alternatives matter more than hitting a requested count. [NBME guidance on one-best-answer items](https://www2.nbme.org/nbme/IWTutorial/eIWW_3/index.html) · [Research on selecting plausible distractors](https://aclanthology.org/2020.bea-1.10/)

## 3. Save generated quizzes and score attempts server-side

Use the existing planner repository and the per-topic record in the `decks` collection. Keep the current top-level flashcard fields readable by existing callers. Add an optional `quiz` field with its own questions, source file, requested count, coverage, and generation timestamp. Use atomic field updates. Quiz regeneration updates only the quiz fields and flashcard regeneration preserves the quiz. Handle topics with flashcards only, a quiz only, both, or neither. Reuse existing topic ownership checks and cleanup when a topic is deleted. Cover concurrent first saves so the topic ends up with both results if both saves succeed.

Use a shape equivalent to this at the repository boundary, adapted to existing project conventions:

```python
quiz = {
    "source_file": "networks.pdf",
    "requested_count": 10,
    "coverage": {"readable_units": 12, "total_pages": 14},
    "questions": [
        {
            "id": "q1",
            "prompt": "Which network metric measures variation in packet delay?",
            "choices": [
                {"id": "c1", "label": "Throughput"},
                {"id": "c2", "label": "Jitter"},
                {"id": "c3", "label": "Latency"},
            ],
            "correct_choice_id": "c2",
            "source": {
                "kind": "page",
                "number": 8,
                "excerpt": "Jitter is the variation in packet delay.",
                "ocr": False,
            },
        },
    ],
}
```

- On **Start quiz**, snapshot the saved questions for that attempt and shuffle the options once per question. Store their stable IDs and preserve their visible order for the rest of the attempt. Grade against the ID on the server. Render the prompt and choice labels initially. Render the correct answer and source excerpt after a valid submission.
- Use a small, per-client attempt state that tracks the current question and each submitted answer. Derive the score from those answers. A repeated click, stale event for the previous question, or invalid option leaves the score consistent. Another browser tab starts an independent attempt. Keep attempt progress in the current planner page. Reopening the topic within that page can resume an in-progress attempt. A page refresh starts a fresh attempt when the student chooses **Start quiz** again.
- Keep the first release focused on one saved quiz per topic and untimed practice with immediate feedback. Use the existing planner generation state and one active generation per topic.

## 4. Implement the UI in the existing Study Planner

Use the current Libre-Library theme, spacing, icons, and buttons. Keep the quiz-taking UI in a dedicated small component. The existing planner remains responsible for topic actions, source selection, and opening the appropriate study view.

| State | What students see |
| --- | --- |
| Topic card | **Study** opens the existing modal shell with **Multiple Choice Q&A** first and **Flashcard** second. Make existing saved content easy to open from either mode. Show a concise count when a quiz exists. |
| Quiz setup | Reuse the existing library picker and upload panel. Add a labeled **Number of questions** integer field with visible guidance for 1–30 and an inline error for invalid input. Use **Generate quiz** as the main action once the source and count are ready, including after choosing a file to upload. |
| Generating | Reuse the existing progress, minimize, and cancel interactions. Announce meaningful status changes. Show the actual number generated if it falls short. |
| Ready | Show the number of questions and source coverage. Make **Start quiz** the main action. Offer **Generate new quiz** as a secondary action. |
| Answering | Show one question at a time with “Question 3 of 8.” Use a labeled single-select radio group. Make the entire answer row tappable. Let students change their choice until they select **Check answer**. |
| Feedback | Lock the submitted choice. Display **Correct** or **Incorrect** in text, mark the selected and correct answers clearly, and show the short source excerpt and location. Use **Next question** or **View results** as the main action. |
| Results | Show a score such as **6 of 8 correct**. Offer **Review missed questions** when applicable and **Try again**. The review shows the student's answer, the correct answer, and the source passage. |
| Empty or failed | Explain the specific issue and offer a clear next action. Keep an existing saved quiz accessible after an unsuccessful regeneration. |

Use full-width answer rows with a minimum 44 CSS px hit area as a design target. Make long questions and choices wrap naturally at 320 CSS px and keep scrollable content and visible focus clear of fixed controls. Keep one visually dominant action per state. Keep text contrast legible, honor reduced motion, and use text alongside color for answer feedback. Give icon controls accessible names. Support keyboard-only use with Tab, Shift+Tab, arrow keys, Space, and the standard activation behavior for buttons. Scope keyboard behavior to the active mode so flashcard shortcuts cannot interfere. Move focus to the next question heading or results heading on navigation, announce answer feedback without stealing focus, and restore focus to the invoking control when the dialog closes. [W3C radio-group pattern](https://www.w3.org/WAI/ARIA/apg/patterns/radio/) · [W3C modal-dialog pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/) · [W3C status-message guidance](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)

## 5. Verify the feature before delivery

- **Generation tests.** Exercise requests for 1 and 30 on suitable fixtures and reject invalid counts. Include a late-page concept, related wrong answers, an alias that must be excluded, repeated facts, and material with too few plausible choices. Assert the actual count, correct option ID, unique choices, source evidence, coverage, and zero model calls.
- **Persistence and attempt tests.** Verify flashcard-to-quiz and quiz-to-flashcard regeneration, partial generation, cancelled and failed regeneration, legacy decks, and independent browser attempts. Test double submission, stale question IDs, correct final scores, review of missed questions, and a clean retry.
- **Browser tests.** Follow the existing Playwright fixture pattern under `browser_checks/`. Exercise setup, upload or library selection, answering, feedback, results, retry, and opening an existing flashcard deck. Check desktop and a phone-sized viewport, including long text at 320 CSS px and keyboard-only use. Confirm focus order, radio selection, status announcements, and layout during loading, feedback, empty, and error states.
- **Real lesson quality check.** Sample a short digital lesson with sparse definitions, a longer textbook with later chapters, and a scanned PDF if available. For each, record the requested count, generated count, represented sections, elapsed time, and a spot-check of correct answers and wrong choices against the source. Fix any ambiguous or unsupported items found in that review. Report sample limits and unavailable fixtures.
- **Regression checks.** Run the focused planner and extraction tests and the full suite with `python -m unittest discover -s tests`. Use the repository's configured lint and type-check commands for the changed code and run `git diff --check`. Compare any suite failures with the baseline and report which ones are new. Update the planner section of `README.md` with the actual quiz behavior.

Finish with links to the changed modules and summarize the user flow, shared code, test results, and real-lesson counts. State any relevant quality or coverage limitations using observed evidence. Keep the final response grounded in the implementation and the checks that actually ran.
