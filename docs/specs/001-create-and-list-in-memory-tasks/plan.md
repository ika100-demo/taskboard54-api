---
spec_id: 001-create-and-list-in-memory-tasks
shape: service-python
spec_hash: 333b7b72ef88
summary: In-memory task store with POST /tasks and GET /tasks, validation and a 1000-task limit
tasks:
  - id: t1
    title: Add thread-safe in-memory TaskStore with id sequence and limit
    files: [src/taskboard54_api/task_store.py, tests/test_task_store.py]
    covers: [AC-001.3, AC-001.7, AC-001.8]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Add POST/GET /tasks router with validation and wire it into the app
    files: [src/taskboard54_api/tasks_api.py, src/taskboard54_api/main.py, tests/test_tasks_api.py]
    covers: [AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7, AC-001.8]
    parallel_safe: true
    depends_on: [t1]
    done: true
---

# Plan — 001 Create and list in-memory tasks

Design and contract: [design.md](design.md). No new packages (FastAPI and Pydantic are already dependencies), no new environment variables, no gitops change.

## t1 — Add thread-safe in-memory TaskStore with id sequence and limit

**Files:** src/taskboard54_api/task_store.py, tests/test_task_store.py
**Covers:** AC-001.3, AC-001.7, AC-001.8
**Goal:** a framework-free store that hands out sequential ids from 1, keeps tasks in creation order, refuses the task beyond `MAX_TASKS`, and is safe under concurrent calls from FastAPI's thread pool.

**Implementation notes:**
- `MAX_TASKS: Final = 1000`; frozen dataclass `Task(id, title, due_date: date | None, created_at: datetime)`; `TaskLimitReachedError(Exception)`.
- `TaskStore.__init__(max_tasks: int = MAX_TASKS)`; one `threading.Lock` guards `add` and `list`.
- `add(title, due_date) -> Task`: under the lock, raise `TaskLimitReachedError` when `len >= max_tasks` (nothing changes), else id = previous + 1 (first 1), `created_at = datetime.now(UTC)`, append, return.
- `list() -> list[Task]`: a copy in insertion order.
- Unit tests: ids 1, 2, 3; order preserved; `created_at` is UTC-aware; a fresh store is empty and restarts at id 1; at the limit `add` raises and the length stays (use a small `max_tasks` and also one run with the default 1000); concurrent `add` from several threads yields unique consecutive ids.

**Done when:** `tests/test_task_store.py` passes and `devbox run quality` is clean. The acceptance tests need t2.

## t2 — Add POST/GET /tasks router with validation and wire it into the app

**Files:** src/taskboard54_api/tasks_api.py, src/taskboard54_api/main.py, tests/test_tasks_api.py
**Covers:** AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7, AC-001.8
**Goal:** expose the store over HTTP exactly as the contract in design.md states.

**Implementation notes:**
- `TaskCreate`: `title: Annotated[str, Field(strict=True, min_length=1, max_length=200)]`, after-validator rejecting `title.strip() == ""` with `ValueError` (title stored unchanged); `due_date: date | None = None` with a `mode="before"` validator: `None` passes, otherwise require a `str` matching `^\d{4}-\d{2}-\d{2}$` and a successful `date.fromisoformat`, else `ValueError`. Extra fields ignored (default).
- `TaskOut(id, title, due_date, created_at)` built from `Task`.
- `get_task_store(request) -> TaskStore` returns `request.app.state.task_store`.
- `POST /tasks` (sync `def`, `status_code=201`, `response_model=TaskOut`): `store.add(...)`; on `TaskLimitReachedError` raise `HTTPException(409, detail=f"Task limit of {MAX_TASKS} reached")`.
- `GET /tasks` (`response_model=list[TaskOut]`): `store.list()`.
- `main.py`: `app.state.task_store = TaskStore()` and `app.include_router(router)`; probes, `/ping` and `/metrics` unchanged.
- Unit tests (`TaskCreate` and the router via `TestClient` with a fresh `app.state.task_store = TaskStore()` per test): the `type`/`loc` per invalid case from the contract, `"2027-01-15T00:00:00"` and an integer `due_date` refused, extra fields ignored, `created_at` ends in `Z`, 409 body text with a store of `max_tasks=1`.

**Done when:** the acceptance tests for AC-001.1 to AC-001.8 (including the smoke tests for AC-001.1 to AC-001.3 run in-process) and `tests/test_tasks_api.py` pass, and `devbox run quality` is clean.
