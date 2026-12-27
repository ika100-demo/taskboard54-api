# Design — 001 Create and list in-memory tasks

## Decisions

- The store is one `TaskStore` object per process, held on `app.state.task_store` and handed to the routes through a FastAPI dependency (`get_task_store`). Tests simulate a restart (AC-001.8) and isolate each other by assigning a fresh `TaskStore()` to `app.state.task_store`; no module reload and no reset hook in production code.
- `TaskStore` guards ids, the list and the limit check with one `threading.Lock`: the routes are sync `def` endpoints that FastAPI runs in a thread pool, so two concurrent `POST`s must not get the same id or exceed the limit (AC-001.3, AC-001.7).
- Validation stays with Pydantic and FastAPI's native `422` body (A7); no custom error handler. `title` is a strict string so numbers, booleans and objects are refused instead of coerced (AC-001.5).
- `due_date` is checked by a `mode="before"` validator that only accepts a JSON string matching `^\d{4}-\d{2}-\d{2}$` and then parses it with `date.fromisoformat`: Pydantic's lax `date` would also accept `"2027-01-15T00:00:00"` and Unix timestamps, which AC-001.6 forbids.
- The limit 1000 is a module constant `MAX_TASKS`, not an environment variable: the spec fixes the value (A8) and nothing needs to tune it.
- Routes live in their own `APIRouter` module, included by `main.py`, so `main.py` keeps only app wiring and probes.
- No ADR: every choice here is local to this feature.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard54_api/task_store.py` | `Task` record, `TaskStore` (add, list, limit, id sequence, lock), `MAX_TASKS`, `TaskLimitReachedError` | new |
| `src/taskboard54_api/tasks_api.py` | `TaskCreate` / `TaskOut` schemas, `APIRouter` with `POST /tasks` and `GET /tasks`, `get_task_store` dependency | new |
| `src/taskboard54_api/main.py` | sets `app.state.task_store = TaskStore()`, `app.include_router(tasks_router)` | changed |

```python
# task_store.py
MAX_TASKS: Final = 1000

@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due_date: date | None
    created_at: datetime          # timezone-aware, UTC

class TaskLimitReachedError(Exception): ...

class TaskStore:
    def __init__(self, max_tasks: int = MAX_TASKS) -> None: ...
    def add(self, title: str, due_date: date | None) -> Task:
        # under lock: if len(tasks) >= max_tasks: raise TaskLimitReachedError
        # id = last id + 1 (first is 1); created_at = datetime.now(UTC); append; return
    def list(self) -> list[Task]:  # copy, creation order, oldest first
```

```python
# tasks_api.py
router = APIRouter()

def get_task_store(request: Request) -> TaskStore:
    return request.app.state.task_store

class TaskCreate(BaseModel):          # extra fields ignored (Pydantic default, A10)
    title: Annotated[str, Field(strict=True, min_length=1, max_length=200)]
    due_date: date | None = None
    # field_validator("title"): reject when title.strip() == "" (stored unchanged, A3)
    # field_validator("due_date", mode="before"): None passes; else must be str
    #   matching ^\d{4}-\d{2}-\d{2}$ and date.fromisoformat must succeed, else ValueError

class TaskOut(BaseModel):
    id: int
    title: str
    due_date: date | None
    created_at: datetime
```

## Contract

Both endpoints are at the service root, unauthenticated, JSON in and out.

**`POST /tasks`**

Request body (JSON object; unknown fields are ignored):

| Field | Type | Rule |
|---|---|---|
| `title` | string | required; 1–200 characters; at least one non-whitespace character; stored exactly as sent (AC-001.5) |
| `due_date` | string `YYYY-MM-DD` or `null` | optional, default `null`; must be a real calendar date; past dates allowed (AC-001.2, AC-001.6) |

Responses:

- `201` — the created task (AC-001.1, AC-001.2):
  ```json
  {"id": 1, "title": "Buy milk", "due_date": "2027-01-15", "created_at": "2026-12-27T10:15:30.123456Z"}
  ```
  `id` is a positive integer, 1 for the first task of the process, then +1 per task (AC-001.3, AC-001.8). `created_at` is ISO 8601 in UTC, ending in `Z` (Pydantic's serialization of an aware UTC datetime). `due_date` is `null` when omitted or sent as `null`.
- `422` — FastAPI's native validation body; nothing is stored (AC-001.5, AC-001.6):
  ```json
  {"detail": [{"type": "<pydantic error type>", "loc": ["body", "title"], "msg": "<text>", "input": "<value>"}]}
  ```
  The offending field is named by the last element of `loc`: `"title"` or `"due_date"`. Error `type` per case: missing title `missing`; non-string title `string_type`; empty title `string_too_short`; longer than 200 `string_too_long`; whitespace only `value_error`; bad `due_date` `value_error`. Tests should assert the `loc` field name and status, not `msg` text.
- `409` — the store already holds 1000 tasks; nothing is stored (AC-001.7):
  ```json
  {"detail": "Task limit of 1000 reached"}
  ```
  The limit is checked only after the body validated, so an invalid body at the limit still gets `422`.

**`GET /tasks`**

- `200` — JSON array of every task in creation order, oldest first, each in the same shape and with the same values as its `201` response; `[]` when there are none (AC-001.3, AC-001.4). No query parameters, no pagination.

## Data

In memory only: a `list[Task]` and the next id inside `TaskStore`, both lost when the process ends (AC-001.8, A9). At most 1000 tasks (≈ a few hundred KB at the 200-character title cap). Each replica keeps its own list; the service is expected to run as one instance.
