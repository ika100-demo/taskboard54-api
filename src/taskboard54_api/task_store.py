"""Thread-safe in-memory task store."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final

MAX_TASKS: Final = 1000


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due_date: date | None
    created_at: datetime


class TaskLimitReachedError(Exception):
    """Raised when the store already holds the maximum number of tasks."""


class TaskStore:
    def __init__(self, max_tasks: int = MAX_TASKS) -> None:
        self._max_tasks = max_tasks
        self._tasks: list[Task] = []
        self._lock = threading.Lock()

    def add(self, title: str, due_date: date | None) -> Task:
        with self._lock:
            if len(self._tasks) >= self._max_tasks:
                raise TaskLimitReachedError(f"limit of {self._max_tasks} tasks reached")
            task = Task(
                id=len(self._tasks) + 1,
                title=title,
                due_date=due_date,
                created_at=datetime.now(UTC),
            )
            self._tasks.append(task)
            return task

    def list(self) -> list[Task]:
        with self._lock:
            return list(self._tasks)
