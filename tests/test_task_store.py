"""Unit tests for the in-memory TaskStore."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date

import pytest

from taskboard54_api.task_store import MAX_TASKS, TaskLimitReachedError, TaskStore


def test_ids_are_sequential_from_one() -> None:
    store = TaskStore()
    assert [store.add(t, None).id for t in ("a", "b", "c")] == [1, 2, 3]


def test_list_preserves_creation_order() -> None:
    store = TaskStore()
    store.add("a", date(2030, 1, 1))
    store.add("b", None)
    tasks = store.list()
    assert [t.title for t in tasks] == ["a", "b"]
    assert tasks[0].due_date == date(2030, 1, 1)
    assert tasks[1].due_date is None


def test_list_returns_copy() -> None:
    store = TaskStore()
    store.add("a", None)
    store.list().clear()
    assert len(store.list()) == 1


def test_created_at_is_utc_aware() -> None:
    task = TaskStore().add("a", None)
    assert task.created_at.tzinfo is not None
    assert task.created_at.utcoffset() == UTC.utcoffset(None)


def test_fresh_store_is_empty_and_restarts_at_one() -> None:
    first = TaskStore()
    first.add("a", None)
    first.add("b", None)
    second = TaskStore()
    assert second.list() == []
    assert second.add("c", None).id == 1


def test_limit_refuses_and_keeps_length() -> None:
    store = TaskStore(max_tasks=3)
    for i in range(3):
        store.add(f"t{i}", None)
    with pytest.raises(TaskLimitReachedError):
        store.add("extra", None)
    assert len(store.list()) == 3


def test_default_limit_is_1000() -> None:
    store = TaskStore()
    for i in range(MAX_TASKS):
        store.add(f"t{i}", None)
    with pytest.raises(TaskLimitReachedError):
        store.add("extra", None)
    assert len(store.list()) == MAX_TASKS == 1000


def test_concurrent_adds_get_unique_consecutive_ids() -> None:
    store = TaskStore()
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = list(pool.map(lambda i: store.add(f"t{i}", None), range(200)))
    assert sorted(t.id for t in tasks) == list(range(1, 201))
    assert [t.id for t in store.list()] == list(range(1, 201))
