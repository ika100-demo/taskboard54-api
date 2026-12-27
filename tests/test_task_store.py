"""Unit tests for the Postgres-backed TaskStore."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date

import psycopg
import pytest

from taskboard54_api.task_store import (
    MAX_TASKS,
    StorageUnavailableError,
    TaskLimitReachedError,
    TaskStore,
)


def test_default_limit_is_1000() -> None:
    assert MAX_TASKS == 1000


def test_ids_increase_and_survive_new_store(task_store: TaskStore, database_url: str) -> None:
    first = [task_store.add(t, None).id for t in ("a", "b", "c")]
    assert first == sorted(set(first))
    assert all(i > 0 for i in first)
    assert TaskStore(database_url).add("d", None).id > first[-1]


def test_list_preserves_creation_order(task_store: TaskStore) -> None:
    task_store.add("a", date(2030, 1, 1))
    task_store.add("b", None)
    tasks = task_store.list()
    assert [t.title for t in tasks] == ["a", "b"]
    assert tasks[0].due_date == date(2030, 1, 1)
    assert tasks[1].due_date is None


def test_created_at_is_utc_aware_and_identical_in_list(task_store: TaskStore) -> None:
    task = task_store.add("a", None)
    assert task.created_at.tzinfo is not None
    assert task.created_at.utcoffset() == UTC.utcoffset(None)
    assert task_store.list() == [task]


def test_schema_created_on_first_use_and_idempotent(
    task_store: TaskStore, database_url: str
) -> None:
    assert task_store.list() == []
    task_store.ensure_schema()
    task_store.ensure_schema()
    with psycopg.connect(database_url) as conn:
        row = conn.execute("SELECT to_regclass('tasks')").fetchone()
    assert row is not None
    assert row[0] == "tasks"


def test_limit_refuses_and_stores_nothing(database_url: str) -> None:
    store = TaskStore(database_url, max_tasks=3)
    for i in range(3):
        store.add(f"t{i}", None)
    with pytest.raises(TaskLimitReachedError):
        store.add("extra", None)
    assert len(store.list()) == 3


def test_concurrent_adds_from_two_stores_respect_limit(database_url: str) -> None:
    stores = [TaskStore(database_url, max_tasks=5), TaskStore(database_url, max_tasks=5)]
    stores[0].ensure_schema()

    def attempt(i: int) -> bool:
        try:
            stores[i % 2].add(f"t{i}", None)
        except TaskLimitReachedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(20)))
    assert results.count(True) == 5
    assert len(stores[0].list()) == 5


def test_missing_database_url_is_unavailable() -> None:
    with pytest.raises(StorageUnavailableError):
        TaskStore(None).list()


def test_refused_port_is_unavailable() -> None:
    with pytest.raises(StorageUnavailableError):
        TaskStore("postgresql://127.0.0.1:1/none").ping()
