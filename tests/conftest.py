"""Shared pytest fixtures."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from taskboard54_api.main import app
from taskboard54_api.task_store import TaskStore


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """TEST_DATABASE_URL, else a postgres:16-alpine container started once per session."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    try:
        from testcontainers.postgres import PostgresContainer

        container: Any = PostgresContainer("postgres:16-alpine")
        container.start()
    except Exception as exc:  # noqa: BLE001 - any failure to reach Docker
        pytest.fail(f"the tests need Docker or TEST_DATABASE_URL ({exc})")
    try:
        yield re.sub(r"^postgresql\+\w+://", "postgresql://", container.get_connection_url())
    finally:
        container.stop()


@pytest.fixture()
def database_url(postgres_url: str) -> str:
    """The test database with no tasks table: every test starts empty."""
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS tasks")
    return postgres_url


@pytest.fixture()
def task_store(database_url: str) -> TaskStore:
    """A TaskStore on the empty test database."""
    return TaskStore(database_url)


@pytest.fixture()
def client(task_store: TaskStore) -> Iterator[TestClient]:
    """A TestClient on the test database (no lifespan: `with client:` runs the startup)."""
    previous = app.state.task_store
    app.state.task_store = task_store
    try:
        yield TestClient(app)
    finally:
        app.state.task_store = previous


@pytest.fixture()
def contract_send(client: TestClient) -> Callable[[str, Any], tuple[int, Any]]:
    """Send contract cases through the client; JSON body or text."""

    def send(endpoint: str, body: Any) -> tuple[int, Any]:
        method, path = endpoint.split(" ", 1)
        response = client.request(method, path, json=body)
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, response.text

    return send
