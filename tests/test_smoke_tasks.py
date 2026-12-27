"""Smoke tests for spec 001 (AC-001.1, AC-001.2, AC-001.3), through SMOKE_BASE_URL only."""

from __future__ import annotations

import json
import re
import urllib.request
import uuid
from typing import Any

import pytest

ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|\+00:00)$")


def _request(base: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.status, json.load(response)


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_create_task_with_due_date(smoke_base_url: str) -> None:  # AC-001.1
    title = f"smoke-{uuid.uuid4()}"
    payload = {"title": title, "due_date": "2027-01-15"}
    status, body = _request(smoke_base_url, "POST", "/tasks", payload)
    assert status == 201
    assert isinstance(body["id"], int) and body["id"] > 0
    assert body["title"] == title
    assert body["due_date"] == "2027-01-15"
    assert ISO_UTC.match(body["created_at"])


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_create_task_without_due_date(smoke_base_url: str) -> None:  # AC-001.2
    title = f"smoke-{uuid.uuid4()}"
    status, body = _request(smoke_base_url, "POST", "/tasks", {"title": title})
    assert status == 201
    assert body["due_date"] is None


@pytest.mark.smoke
@pytest.mark.writes
def test_smoke_created_task_is_listed(smoke_base_url: str) -> None:  # AC-001.3
    title = f"smoke-{uuid.uuid4()}"
    _, created = _request(smoke_base_url, "POST", "/tasks", {"title": title})
    status, tasks = _request(smoke_base_url, "GET", "/tasks")
    assert status == 200
    assert created in tasks
    ids = [t["id"] for t in tasks]
    assert ids == sorted(ids)


@pytest.mark.smoke
def test_smoke_list_tasks_read_only(smoke_base_url: str) -> None:  # AC-001.3
    status, tasks = _request(smoke_base_url, "GET", "/tasks")
    assert status == 200
    assert isinstance(tasks, list)
    for task in tasks:
        assert {"id", "title", "due_date", "created_at"} <= set(task)
    ids = [t["id"] for t in tasks]
    assert ids == sorted(ids)
