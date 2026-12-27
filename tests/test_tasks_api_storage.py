"""Storage outage behaviour of POST/GET /tasks and /ready."""

from __future__ import annotations

import time
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from scripts.outage_proxy import OutageProxy
from taskboard54_api.main import app
from taskboard54_api.task_store import TASKS_LOCK_KEY, TaskStore

UNAVAILABLE = {"detail": "Task storage is unavailable"}


@pytest.fixture()
def use_store() -> Iterator[object]:
    previous = app.state.task_store
    try:
        yield None
    finally:
        app.state.task_store = previous


def _client(store: TaskStore) -> TestClient:
    app.state.task_store = store
    return TestClient(app)


@pytest.mark.usefixtures("use_store")
def test_no_database_url_answers_503() -> None:
    client = _client(TaskStore(None))
    post = client.post("/tasks", json={"title": "a"})
    assert (post.status_code, post.json()) == (503, UNAVAILABLE)
    get = client.get("/tasks")
    assert (get.status_code, get.json()) == (503, UNAVAILABLE)


@pytest.mark.usefixtures("use_store")
def test_outage_then_recovery(database_url: str) -> None:
    with OutageProxy.for_url(database_url) as proxy:
        client = _client(TaskStore(proxy.url))
        assert client.post("/tasks", json={"title": "before"}).status_code == 201
        proxy.cut()
        post = client.post("/tasks", json={"title": "during"})
        assert (post.status_code, post.json()) == (503, UNAVAILABLE)
        get = client.get("/tasks")
        assert (get.status_code, get.json()) == (503, UNAVAILABLE)
        assert client.get("/ready").status_code == 503
        proxy.restore()
        assert client.get("/ready").status_code == 200
        assert client.post("/tasks", json={"title": "after"}).status_code == 201
        titles = [t["title"] for t in client.get("/tasks").json()]
        assert titles == ["before", "after"]


def test_held_lock_answers_503_within_timeout(client: TestClient, database_url: str) -> None:
    assert client.get("/tasks").status_code == 200
    with psycopg.connect(database_url) as holder:
        holder.execute("SELECT pg_advisory_lock(%s)", (TASKS_LOCK_KEY,))
        try:
            start = time.monotonic()
            response = client.post("/tasks", json={"title": "blocked"})
            elapsed = time.monotonic() - start
        finally:
            holder.execute("SELECT pg_advisory_unlock(%s)", (TASKS_LOCK_KEY,))
            holder.commit()
    assert (response.status_code, response.json()) == (503, UNAVAILABLE)
    assert elapsed < 7
    assert client.get("/tasks").json() == []


def test_nul_title_is_422_on_title(client: TestClient) -> None:
    response = client.post("/tasks", json={"title": "a\u0000b"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "title"
    assert client.get("/tasks").json() == []
