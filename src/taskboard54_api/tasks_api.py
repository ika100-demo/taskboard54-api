"""POST/GET /tasks routes backed by the in-memory TaskStore."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from .task_store import MAX_TASKS, StorageUnavailableError, TaskLimitReachedError, TaskStore

router = APIRouter()
log = structlog.get_logger(__name__)

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


def get_task_store(request: Request) -> TaskStore:
    store: TaskStore = request.app.state.task_store
    return store


class TaskCreate(BaseModel):
    title: Annotated[str, Field(strict=True, min_length=1, max_length=200)]
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if value.strip() == "":
            raise ValueError("title must not be blank")
        if "\x00" in value:
            raise ValueError("title must not contain NUL characters")
        return value

    @field_validator("due_date", mode="before")
    @classmethod
    def _due_date_iso(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str) or _DATE_RE.fullmatch(value) is None:
            raise ValueError("due_date must be a date in YYYY-MM-DD format")
        return date.fromisoformat(value)


class TaskOut(BaseModel):
    id: int
    title: str
    due_date: date | None
    created_at: datetime


StoreDep = Annotated[TaskStore, Depends(get_task_store)]


def _unavailable(exc: Exception) -> HTTPException:
    log.warning("task_storage_unavailable", error=type(exc).__name__)
    return HTTPException(status_code=503, detail="Task storage is unavailable")


@router.post("/tasks", status_code=201, response_model=TaskOut)
def create_task(payload: TaskCreate, store: StoreDep) -> TaskOut:
    try:
        task = store.add(payload.title, payload.due_date)
    except TaskLimitReachedError:
        raise HTTPException(status_code=409, detail=f"Task limit of {MAX_TASKS} reached") from None
    except StorageUnavailableError as exc:
        raise _unavailable(exc) from None
    return TaskOut(id=task.id, title=task.title, due_date=task.due_date, created_at=task.created_at)


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(store: StoreDep) -> list[TaskOut]:
    try:
        tasks = store.list()
    except StorageUnavailableError as exc:
        raise _unavailable(exc) from None
    return [
        TaskOut(id=t.id, title=t.title, due_date=t.due_date, created_at=t.created_at) for t in tasks
    ]
