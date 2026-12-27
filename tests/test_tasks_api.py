"""Unit tests for the /tasks router and TaskCreate validation."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from taskboard54_api.main import app
from taskboard54_api.task_store import TaskStore


@pytest.fixture(autouse=True)
def _fresh_store() -> Iterator[None]:
    app.state.task_store = TaskStore()
    yield
    app.state.task_store = TaskStore()


@pytest.mark.parametrize(
    ("body", "error_type", "field"),
    [
        ({}, "missing", "title"),
        ({"title": 123}, "string_type", "title"),
        ({"title": ""}, "string_too_short", "title"),
        ({"title": "x" * 201}, "string_too_long", "title"),
        ({"title": "   "}, "value_error", "title"),
        ({"title": "a", "due_date": "2027-02-30"}, "value_error", "due_date"),
        ({"title": "a", "due_date": "15.01.2027"}, "value_error", "due_date"),
        ({"title": "a", "due_date": "2027-01-15T00:00:00"}, "value_error", "due_date"),
        ({"title": "a", "due_date": 1800000000}, "value_error", "due_date"),
    ],
)
def test_invalid_body_error_type_and_loc(
    client: TestClient, body: dict[str, Any], error_type: str, field: str
) -> None:
    response = client.post("/tasks", json=body)
    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["type"] == error_type
    assert error["loc"][-1] == field


def test_extra_fields_ignored(client: TestClient) -> None:
    response = client.post("/tasks", json={"title": "a", "extra": 1})
    assert response.status_code == 201
    assert "extra" not in response.json()


def test_created_at_ends_in_z(client: TestClient) -> None:
    response = client.post("/tasks", json={"title": "a"})
    assert response.json()["created_at"].endswith("Z")


def test_limit_conflict_body(client: TestClient) -> None:
    app.state.task_store = TaskStore(max_tasks=1)
    assert client.post("/tasks", json={"title": "a"}).status_code == 201
    response = client.post("/tasks", json={"title": "b"})
    assert response.status_code == 409
    assert response.json() == {"detail": "Task limit of 1000 reached"}
    assert client.post("/tasks", json={"title": ""}).status_code == 422
