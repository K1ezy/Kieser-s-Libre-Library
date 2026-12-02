import uuid
import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from core.database.repositories.base_repository import BaseRepository

logger = logging.getLogger("PLANNER_REPOSITORY")

class PlannerRepository(BaseRepository):
    """
    Dedicated repository for planner tasks, deadlines, priorities,
    and associated flashcard decks.
    """

    async def add_task(
        self,
        title: str,
        user_id: Optional[str] = None,
        due_date: str = "",
        priority: str = "medium",
        subject: str = "",
        linked_book_id: Optional[str] = None,
        linked_book_title: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Creates a planner task indexed by user_id and synchronized across UI."""
        if self.db is None or not title: return None
        try:
            task = {
                "id": str(uuid.uuid4()),
                "user_id": str(user_id) if user_id else "default",
                "title": title.strip(),
                "subject": subject or "General",
                "due_date": due_date or "No date",
                "priority": priority or "medium",
                "completed": False,
                "status": "todo",
                "linked_book_id": linked_book_id,
                "linked_book_title": linked_book_title,
                "created_at": datetime.now(timezone.utc)
            }
            await self.db['tasks'].insert_one(task)
            return task
        except Exception as e:
            logger.error(f"Add Task Error: {e}")
            return None

    async def get_tasks(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieves tasks for a specific user, with fallback to all tasks or legacy planner."""
        if self.db is None: return []
        try:
            query = {"user_id": user_id} if user_id else {}
            cursor = self.db['tasks'].find(query).sort("created_at", -1)
            tasks = await cursor.to_list(length=300)
            if not tasks:
                # Check legacy planner collection for backward compatibility using same user filter
                cursor2 = self.db['planner'].find(query).sort("created_at", -1)
                tasks = await cursor2.to_list(length=300)
            return tasks
        except Exception as e:
            logger.error(f"Get Tasks Error: {e}")
            return []

    async def toggle_task_status(self, task_id: str, completed: Optional[bool] = None) -> bool:
        """Toggles or updates completion status on tasks."""
        if self.db is None: return False
        try:
            task = await self.db['tasks'].find_one({"id": task_id})
            target_coll = 'tasks'
            if not task:
                task = await self.db['planner'].find_one({"id": task_id})
                target_coll = 'planner'
            if not task: return False

            new_val = not task.get('completed', False) if completed is None else completed
            new_status = "done" if new_val else "todo"
            await self.db[target_coll].update_one(
                {"id": task_id},
                {"$set": {"completed": new_val, "status": new_status}}
            )
            return True
        except Exception as e:
            logger.error(f"Toggle Task Error: {e}")
            return False

    async def update_task_status(self, task_id: str, new_status: str) -> bool:
        is_done = new_status.lower() in ("done", "completed", "true")
        return await self.toggle_task_status(task_id, completed=is_done)

    async def delete_task(self, task_id: str) -> bool:
        if self.db is None: return False
        try:
            await self.db['tasks'].delete_one({"id": task_id})
            await self.db['planner'].delete_one({"id": task_id})
            await self.delete_deck(task_id)
            return True
        except Exception as e:
            logger.error(f"Delete Task Error: {e}")
            return False

    async def _atomic_upsert_deck_fields(self, task_id: str, set_fields: Dict[str, Any]) -> bool:
        """Atomically updates fields on a topic's deck record, safe under concurrent first saves."""
        if self.db is None:
            return False
        update_doc = {
            '$set': set_fields,
            '$setOnInsert': {'id': f'deck-{task_id}'},
        }
        try:
            await self.db['decks'].update_one({'task_id': task_id}, update_doc, upsert=True)
            return True
        except Exception as e:
            # Handle concurrent first-save race on unique id index (MongoDB E11000)
            is_dup = getattr(e, 'code', None) == 11000 or 'DuplicateKey' in type(e).__name__
            if is_dup:
                try:
                    await self.db['decks'].update_one({'task_id': task_id}, {'$set': set_fields}, upsert=False)
                    return True
                except Exception as retry_err:
                    logger.error(f"Atomic Deck Retry Error: {retry_err}")
                    return False
            logger.error(f"Save Deck Fields Error: {e}")
            return False

    async def save_deck(
        self,
        task_id: str,
        source_file: str,
        cards: list,
        *,
        coverage: Optional[dict] = None,
        source_book_id: Optional[str] = None,
    ) -> bool:
        """Saves a flashcard deck linked to a planner task without touching any saved quiz."""
        fields: Dict[str, Any] = {
            'created_at': datetime.now(timezone.utc),
            'source_file': source_file,
            'cards': cards,
            'coverage': coverage or {},
            'source_book_id': source_book_id,
        }
        return await self._atomic_upsert_deck_fields(task_id, fields)

    async def save_quiz(
        self,
        task_id: str,
        source_file: str,
        questions: list,
        *,
        requested_count: int,
        coverage: Optional[dict] = None,
        source_book_id: Optional[str] = None,
    ) -> bool:
        """Saves a practice quiz linked to a planner task without touching any saved flashcards."""
        quiz_doc = {
            'source_file': source_file,
            'source_book_id': source_book_id,
            'requested_count': requested_count,
            'coverage': coverage or {},
            'questions': questions,
            'generated_at': datetime.now(timezone.utc),
        }
        return await self._atomic_upsert_deck_fields(task_id, {'quiz': quiz_doc})

    async def record_quiz_score(self, task_id: str, correct: int, total: int) -> bool:
        """Atomically stores the latest completed quiz score without touching flashcards or questions."""
        if self.db is None or total <= 0:
            return False
        pct = round((correct / total) * 100)
        try:
            await self.db['decks'].update_one(
                {'task_id': task_id},
                {
                    '$set': {
                        'quiz.last_score': {
                            'correct': int(correct),
                            'total': int(total),
                            'percent': int(pct),
                            'completed_at': datetime.now(timezone.utc),
                        }
                    }
                },
                upsert=False,
            )
            return True
        except Exception as e:
            logger.error(f"Record Quiz Score Error: {e}")
            return False

    async def get_deck(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves flashcard deck and optional quiz for a task."""
        if self.db is None: return None
        try:
            return await self.db['decks'].find_one({'task_id': task_id})
        except Exception: return None

    async def get_decks_for_tasks(self, task_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Retrieves deck/quiz records for multiple tasks in a single query."""
        if self.db is None or not task_ids:
            return {}
        try:
            cursor = self.db['decks'].find({'task_id': {'$in': task_ids}})
            docs = await cursor.to_list(length=len(task_ids))
            return {doc['task_id']: doc for doc in docs if doc.get('task_id')}
        except Exception as e:
            logger.error(f"Get Decks Error: {e}")
            return {}

    async def delete_deck(self, task_id: str):
        """Removes a deck by task ID."""
        if self.db is None: return
        try:
            await self.db['decks'].delete_many({'task_id': task_id})
        except Exception: pass
