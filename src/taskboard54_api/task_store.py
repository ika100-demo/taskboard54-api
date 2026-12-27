"""Postgres-backed task store (psycopg 3, one connection per call)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final

import psycopg

MAX_TASKS: Final = 1000
CONNECT_TIMEOUT_S: Final = 3
STATEMENT_TIMEOUT_MS: Final = 5000
TASKS_LOCK_KEY: Final = 5_400_201  # pg_advisory_xact_lock key for schema creation and inserts

_CONNECT_OPTIONS: Final = f"-c statement_timeout={STATEMENT_TIMEOUT_MS} -c timezone=UTC"

_LOCK_SQL: Final = "SELECT pg_advisory_xact_lock(%s)"
_CREATE_SQL: Final = """
CREATE TABLE IF NOT EXISTS tasks (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title      TEXT        NOT NULL,
    due_date   DATE        NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
)
"""
_COUNT_SQL: Final = "SELECT count(*) FROM tasks"
_INSERT_SQL: Final = (
    "INSERT INTO tasks (title, due_date) VALUES (%s, %s) RETURNING id, title, due_date, created_at"
)
_LIST_SQL: Final = "SELECT id, title, due_date, created_at FROM tasks ORDER BY created_at, id"


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due_date: date | None
    created_at: datetime


class TaskLimitReachedError(Exception):
    """Raised when the store already holds the maximum number of tasks."""


class StorageUnavailableError(Exception):
    """Raised when the task database cannot be reached or does not answer in time."""


class TaskStore:
    def __init__(self, database_url: str | None, max_tasks: int = MAX_TASKS) -> None:
        self._database_url = database_url
        self._max_tasks = max_tasks
        self._schema_ready = False

    @property
    def database_url(self) -> str | None:
        return self._database_url

    @classmethod
    def from_env(cls) -> TaskStore:
        return cls(os.environ.get("DATABASE_URL") or None)

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        if self._database_url is None:
            raise StorageUnavailableError("DATABASE_URL is not set")
        try:
            with psycopg.connect(
                self._database_url,
                connect_timeout=CONNECT_TIMEOUT_S,
                options=_CONNECT_OPTIONS,
            ) as conn:
                yield conn
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            raise StorageUnavailableError(type(exc).__name__) from exc

    def ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_LOCK_SQL, (TASKS_LOCK_KEY,))
            conn.execute(_CREATE_SQL)
        self._schema_ready = True

    def _ensure_schema_once(self) -> None:
        if not self._schema_ready:
            self.ensure_schema()

    def add(self, title: str, due_date: date | None) -> Task:
        self._ensure_schema_once()
        with self._connect() as conn:
            conn.execute(_LOCK_SQL, (TASKS_LOCK_KEY,))
            row = conn.execute(_COUNT_SQL).fetchone()
            if row is not None and row[0] >= self._max_tasks:
                conn.rollback()
                raise TaskLimitReachedError(f"limit of {self._max_tasks} tasks reached")
            created = conn.execute(_INSERT_SQL, (title, due_date)).fetchone()
        if created is None:  # pragma: no cover - INSERT ... RETURNING always yields a row
            raise StorageUnavailableError("insert returned no row")
        return _to_task(created)

    def list(self) -> list[Task]:
        self._ensure_schema_once()
        with self._connect() as conn:
            rows = conn.execute(_LIST_SQL).fetchall()
        return [_to_task(r) for r in rows]

    def ping(self) -> None:
        self._ensure_schema_once()
        with self._connect() as conn:
            conn.execute("SELECT 1")


def _to_task(row: tuple[int, str, date | None, datetime]) -> Task:
    return Task(id=row[0], title=row[1], due_date=row[2], created_at=row[3].astimezone(UTC))
