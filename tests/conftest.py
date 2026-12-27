"""Shared pytest fixtures."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from taskboard54_api.main import app
from taskboard54_api.task_store import TaskStore


@pytest.fixture()
def client() -> TestClient:
    """A TestClient for the FastAPI application."""
    return TestClient(app)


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
    return TaskStore(database_url)  # type: ignore[arg-type]
