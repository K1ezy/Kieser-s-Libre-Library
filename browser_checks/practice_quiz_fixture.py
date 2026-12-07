"""Isolated production Study Planner & dedicated study routes for browser checks without MongoDB."""

import os
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Optional

_temp_dir = tempfile.TemporaryDirectory()
_root = Path(_temp_dir.name)
os.environ['NICEGUI_STORAGE_PATH'] = str(_root / 'nicegui')
os.environ['LIBRE_TELEMETRY_DB'] = str(_root / 'telemetry.db')

from nicegui import app, ui

from browser_checks.auth_entry_fixture import login  # noqa: F401
from core.auth.entry_gate import require_page_auth
from core.database.mongo_manager import mongo_db
from ui.pages.planner import planner_flashcards_page, planner_multiple_choice_page, planner_page
from ui.pages.summarizer import summarizer_page
from ui.theme import apply_theme


app.add_static_files('/static', str(Path(__file__).resolve().parents[1] / 'static'))

_lesson_path = _root / 'networks_lesson.txt'
_lesson_path.write_text(
    'Network Metrics\n'
    'Latency is defined as the elapsed interval between a client request and the server response.\n'
    'Throughput is defined as the volume of payload data delivered across a link per second.\n'
    'Jitter is defined as the statistical variation in arrival delay between consecutive packets.\n',
    encoding='utf-8',
)

_empty_path = _root / 'sparse_notes.txt'
_empty_path.write_text(
    '# Outline\n'
    'Chapter 1\n'
    'Review diagram.\n',
    encoding='utf-8',
)

# Starts with zero topics for fixture-user; includes another user's topic to test access isolation
_tasks = [
    {
        'id': 'other-user-topic',
        'user_id': 'other-user',
        'title': 'Private Other Student Topic',
        'due_date': '2026-12-30',
    },
]

_decks = {
    'other-user-topic': {
        'id': 'deck-other-user-topic',
        'task_id': 'other-user-topic',
        'source_file': 'secret.txt',
        'cards': [{'q': 'Secret Card?', 'a': 'Should never leak.'}],
        'quiz': {
            'source_file': 'secret.txt',
            'requested_count': 1,
            'coverage': {'readable_units': 1},
            'questions': [
                {
                    'id': 'q1',
                    'prompt': 'Secret Quiz Prompt?',
                    'choices': [
                        {'id': 'c1', 'label': 'Secret A'},
                        {'id': 'c2', 'label': 'Secret B'},
                        {'id': 'c3', 'label': 'Secret C'},
                    ],
                    'correct_choice_id': 'c1',
                    'source': {'kind': 'section', 'number': 1, 'excerpt': 'Secret excerpt', 'ocr': False},
                }
            ],
        },
    },
}

_books = [
    {'id': 'book-net', 'title': 'Networking Metrics Lesson', 'file_type': 'TXT', 'path': str(_lesson_path)},
    {'id': 'book-empty', 'title': 'Sparse Outline Notes', 'file_type': 'TXT', 'path': str(_empty_path)},
]


async def _add_task(title: str, user_id=None, due_date='', **_kwargs):
    task = {
        'id': f'topic-{uuid.uuid4().hex[:8]}',
        'user_id': str(user_id or 'fixture-user'),
        'title': title.strip(),
        'due_date': due_date or 'No date',
    }
    _tasks.insert(0, task)
    return task


async def _get_tasks(user_id=None):
    if user_id:
        return [dict(t) for t in _tasks if t.get('user_id') == user_id]
    return [dict(t) for t in _tasks]


async def _delete_task(task_id: str):
    _tasks[:] = [t for t in _tasks if t.get('id') != task_id]
    _decks.pop(task_id, None)
    return True


async def _get_deck(task_id: str):
    doc = _decks.get(task_id)
    return dict(doc) if doc else None


async def _get_decks_for_tasks(task_ids):
    return {tid: dict(_decks[tid]) for tid in task_ids if tid in _decks}


async def _save_quiz(
    task_id: str,
    source_file: str,
    questions: list,
    *,
    requested_count: int,
    coverage=None,
    source_book_id=None,
):
    doc = _decks.setdefault(task_id, {'id': f'deck-{task_id}', 'task_id': task_id})
    doc['quiz'] = {
        'source_file': source_file,
        'source_book_id': source_book_id,
        'requested_count': requested_count,
        'coverage': coverage or {},
        'questions': questions,
    }
    return True


async def _record_quiz_score(task_id: str, correct: int, total: int):
    doc = _decks.get(task_id)
    if not doc or not isinstance(doc.get('quiz'), dict) or total <= 0:
        return False
    doc['quiz']['last_score'] = {
        'correct': int(correct),
        'total': int(total),
        'percent': round((correct / total) * 100),
    }
    return True


async def _save_deck(task_id: str, source_file: str, cards: list, *, coverage=None, source_book_id=None):
    doc = _decks.setdefault(task_id, {'id': f'deck-{task_id}', 'task_id': task_id})
    doc['source_file'] = source_file
    doc['source_book_id'] = source_book_id
    doc['cards'] = cards
    doc['coverage'] = coverage or {}
    return True


async def _get_all_books(limit=1000, **_kwargs):
    return list(_books)


async def _get_book_details(book_id: str):
    return next((b for b in _books if b['id'] == book_id), None)


def _resolve_document_path(book_id: str, book_doc=None):
    if book_doc and book_doc.get('path'):
        return book_doc['path']
    found = next((b for b in _books if b['id'] == book_id), None)
    return found['path'] if found else None


async def _profile(**_kwargs):
    return {'id': 'fixture-user', 'name': 'Fixture Student', 'username': 'fixture', 'role': 'student'}


mongo_db.db = object()
mongo_db.add_task = _add_task
mongo_db.get_tasks = _get_tasks
mongo_db.delete_task = _delete_task
mongo_db.get_deck = _get_deck
mongo_db.get_decks_for_tasks = _get_decks_for_tasks
mongo_db.save_quiz = _save_quiz
mongo_db.record_quiz_score = _record_quiz_score
mongo_db.save_deck = _save_deck
mongo_db.get_all_books = _get_all_books
mongo_db.get_book_details = _get_book_details
mongo_db.books.resolve_document_path = _resolve_document_path
mongo_db.get_user_profile = _profile


@ui.page('/planner')
async def fixture_planner():
    if not await require_page_auth():
        return
    app.storage.user['user_id'] = 'fixture-user'
    apply_theme()
    await planner_page()


@ui.page('/planner/multiple-choice')
async def fixture_planner_mc(topic: Optional[str] = None):
    if not await require_page_auth():
        return
    app.storage.user['user_id'] = 'fixture-user'
    apply_theme()
    await planner_multiple_choice_page(topic_id=topic)


@ui.page('/planner/flashcards')
async def fixture_planner_fc(topic: Optional[str] = None):
    if not await require_page_auth():
        return
    app.storage.user['user_id'] = 'fixture-user'
    apply_theme()
    await planner_flashcards_page(topic_id=topic)


@ui.page('/summarizer')
async def fixture_summarizer():
    if not await require_page_auth():
        return
    app.storage.user['user_id'] = 'fixture-user'
    apply_theme()
    await summarizer_page()


if __name__ == '__main__':
    ui.run(
        host='127.0.0.1',
        port=int(sys.argv[1]),
        show=False,
        storage_secret='practice-quiz-fixture-secret',
        reload=False,
    )
