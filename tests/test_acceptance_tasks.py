"""Acceptance tests for spec 001: create and list in-memory tasks."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from taskboard54_api.main import app

ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|\+00:00)$")


def _fresh_store() -> None:
    """Give the app an empty store when the TaskStore class exists (isolation per test)."""
    try:
        from taskboard54_api.task_store import TaskStore
    except ImportError:
        return
    app.state.task_store = TaskStore()


@pytest.fixture(autouse=True)
def _isolated_store() -> Iterator[None]:
    _fresh_store()
    yield
    _fresh_store()


def _post(client: TestClient, body: Any) -> Any:
    return client.post("/tasks", json=body)


def _error_fields(response: Any) -> list[str]:
    return [item["loc"][-1] for item in response.json()["detail"]]


def test_create_task_with_due_date(client: TestClient) -> None:  # AC-001.1
    response = _post(client, {"title": "Buy milk", "due_date": "2027-01-15"})
    assert response.status_code == 201
    body = response.json()
    assert isinstance(body["id"], int) and body["id"] > 0
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2027-01-15"
    assert ISO_UTC.match(body["created_at"])
    created = datetime.fromisoformat(body["created_at"].replace("Z", "+00:00"))
    offset = created.utcoffset()
    assert offset is not None
    assert offset.total_seconds() == 0


def test_unknown_fields_are_ignored(client: TestClient) -> None:  # AC-001.1
    response = _post(client, {"title": "Buy milk", "colour": "red"})
    assert response.status_code == 201
    assert response.json()["title"] == "Buy milk"


def test_create_task_without_due_date(client: TestClient) -> None:  # AC-001.2
    response = _post(client, {"title": "Call Bob"})
    assert response.status_code == 201
    assert response.json()["title"] == "Call Bob"
    assert response.json()["due_date"] is None


def test_create_task_with_null_due_date(client: TestClient) -> None:  # AC-001.2
    response = _post(client, {"title": "Call Bob", "due_date": None})
    assert response.status_code == 201
    assert response.json()["due_date"] is None


def test_list_returns_created_tasks_oldest_first(client: TestClient) -> None:  # AC-001.3
    created = [
        _post(client, {"title": "first", "due_date": "2027-01-15"}),
        _post(client, {"title": "second"}),
        _post(client, {"title": "third", "due_date": "2027-03-01"}),
    ]
    assert [r.status_code for r in created] == [201, 201, 201]
    bodies = [r.json() for r in created]
    assert [b["id"] for b in bodies] == [1, 2, 3]
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == bodies


def test_list_empty_on_fresh_service(client: TestClient) -> None:  # AC-001.4
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"title": 123},
        {"title": None},
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
    ],
    ids=["missing", "not-string", "null", "empty", "whitespace", "too-long"],
)
def test_invalid_title_is_rejected(client: TestClient, body: dict[str, Any]) -> None:  # AC-001.5
    response = _post(client, body)
    assert response.status_code == 422
    assert "title" in _error_fields(response)
    listing = client.get("/tasks")
    assert listing.status_code == 200
    assert listing.json() == []


def test_title_of_200_chars_is_accepted(client: TestClient) -> None:  # AC-001.5
    response = _post(client, {"title": "x" * 200})
    assert response.status_code == 201


@pytest.mark.parametrize("due", ["2027-02-30", "15.01.2027", "2027-01-15T10:00:00"])
def test_invalid_due_date_is_rejected(client: TestClient, due: str) -> None:  # AC-001.6
    response = _post(client, {"title": "Buy milk", "due_date": due})
    assert response.status_code == 422
    assert "due_date" in _error_fields(response)
    listing = client.get("/tasks")
    assert listing.status_code == 200
    assert listing.json() == []


def test_task_limit_of_1000(client: TestClient) -> None:  # AC-001.7
    for n in range(1000):
        response = _post(client, {"title": f"task {n}"})
        assert response.status_code == 201, n
    over = _post(client, {"title": "one too many"})
    assert over.status_code == 409
    detail = over.json()["detail"]
    assert "1000" in detail and "limit" in detail.lower()
    invalid = _post(client, {"title": ""})
    assert invalid.status_code == 422
    listing = client.get("/tasks")
    assert listing.status_code == 200
    assert len(listing.json()) == 1000


def test_restart_loses_tasks_and_restarts_ids(client: TestClient) -> None:  # AC-001.8
    first = _post(client, {"title": "before restart"})
    assert first.status_code == 201
    assert len(client.get("/tasks").json()) == 1

    from taskboard54_api.task_store import TaskStore

    app.state.task_store = TaskStore()  # simulate a restart
    assert client.get("/tasks").json() == []
    again = _post(client, {"title": "after restart"})
    assert again.status_code == 201
    assert again.json()["id"] == 1
