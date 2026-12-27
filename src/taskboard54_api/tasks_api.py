"""POST/GET /tasks routes backed by the in-memory TaskStore."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from .task_store import MAX_TASKS, TaskLimitReachedError, TaskStore

router = APIRouter()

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


@router.post("/tasks", status_code=201, response_model=TaskOut)
def create_task(payload: TaskCreate, store: StoreDep) -> TaskOut:
    try:
        task = store.add(payload.title, payload.due_date)
    except TaskLimitReachedError:
        raise HTTPException(status_code=409, detail=f"Task limit of {MAX_TASKS} reached") from None
    return TaskOut(id=task.id, title=task.title, due_date=task.due_date, created_at=task.created_at)


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(store: StoreDep) -> list[TaskOut]:
    return [
        TaskOut(id=t.id, title=t.title, due_date=t.due_date, created_at=t.created_at)
        for t in store.list()
    ]
