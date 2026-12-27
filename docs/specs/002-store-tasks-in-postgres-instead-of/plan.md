---
spec_id: 002-store-tasks-in-postgres-instead-of
shape: service-python
spec_hash: 4fa8ba8027ea
summary: Postgres-backed TaskStore (psycopg 3, connection per call, advisory-locked limit), 503 on storage outage, database-checked /ready
tasks:
  - id: t1
    title: Add psycopg and testcontainers dependencies
    files: [pyproject.toml, uv.lock]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
  - id: t4
    title: Document DATABASE_URL and the test database
    files: [docs/env-vars.md, docs/project-notes.md]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Postgres-backed TaskStore, test database fixtures and app wiring with database readiness
    files: [src/taskboard54_api/task_store.py, src/taskboard54_api/main.py, tests/conftest.py, tests/test_task_store.py, tests/test_tasks_api.py]
    covers: [AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6, AC-002.7]
    parallel_safe: true
    depends_on: [t1]
    done: true
  - id: t3
    title: Answer 503 on storage outage and refuse NUL in titles
    files: [src/taskboard54_api/tasks_api.py, tests/test_tasks_api_storage.py]
    covers: [AC-002.5, AC-002.6, AC-002.7]
    parallel_safe: true
    depends_on: [t2]
    done: true
---

# Plan — 002 Store tasks in Postgres instead of process memory

Design and contract: [design.md](design.md). No gitops task: `DATABASE_URL` (`uses: postgres`) and `replicas: 2` in dev are wired by the system plan's gitops part. No Dockerfile change (the psycopg binary wheel bundles libpq). Levels: t1, t4 → t2 → t3.

## t1 — Add psycopg and testcontainers dependencies

**Files:** pyproject.toml, uv.lock
**Covers:** none (manifests only)
**Goal:** make the driver and the test database available before the tests that import them.

**Implementation notes:**
- `[project] dependencies`: add `"psycopg[binary]>=3.2"`.
- `[project.optional-dependencies] dev`: add `"testcontainers>=4.8"` (the `testcontainers.postgres` module ships in the core package; no driver extra needed).
- Refresh `uv.lock` through devbox (any `devbox run <script>` runs the init hook's `uv sync --all-extras`, which re-locks); never `uv add`/`pip` directly.
- `devbox run audit` stays clean; a finding is reported, not ignored.

**Done when:** `uv.lock` contains psycopg, psycopg-binary and testcontainers, `devbox run quality` and `devbox run audit` pass.

## t4 — Document DATABASE_URL and the test database

**Files:** docs/env-vars.md, docs/project-notes.md
**Covers:** none (documentation)
**Goal:** operators and developers know the new variable and what the tests need.

**Implementation notes:**
- `docs/env-vars.md`: new section `Storage` with `DATABASE_URL` (default unset → `/ready` and `/tasks` answer `503`; libpq URL such as `postgresql://<host>:5432/<db>`, injected by the system's `uses: postgres`; connect timeout 3 s, statement timeout 5 s fixed in code). Never a `user:pass@` example (secrets scan).
- `docs/project-notes.md` (create): `devbox run test` needs Docker (testcontainers starts `postgres:16-alpine`) or `TEST_DATABASE_URL` pointing to a disposable database whose `tasks` table the tests drop; on a self-hosted runner without Docker set `TEST_DATABASE_URL`. Outage tests use `scripts/outage_proxy.py`.

**Done when:** both files state the above; `devbox run secrets-scan` passes.

## t2 — Postgres-backed TaskStore, test database fixtures and app wiring with database readiness

**Files:** src/taskboard54_api/task_store.py, src/taskboard54_api/main.py, tests/conftest.py, tests/test_task_store.py, tests/test_tasks_api.py
**Covers:** AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6, AC-002.7
**Goal:** replace the in-memory store by the Postgres store of design.md (same `TaskStore` name and `add`/`list` interface), create the table at startup, make `/ready` reflect the database, and give every test a real database. The signature change, the app wiring and the test fixtures are one task because the suite cannot pass with any of them alone.

**Implementation notes:**
- `task_store.py`: rewrite per design.md (Modules): constants, `Task`, `TaskLimitReachedError`, `StorageUnavailableError`, `TaskStore(database_url: str | None, max_tasks=MAX_TASKS)`, `from_env()`; no I/O in `__init__`.
- Private `_connect()` → `psycopg.connect(url, connect_timeout=3, options="-c statement_timeout=5000 -c timezone=UTC")` used as a context manager per call; `database_url is None` → `StorageUnavailableError("DATABASE_URL is not set")`; wrap `psycopg.OperationalError` and `psycopg.InterfaceError` into `StorageUnavailableError` (chain with `from`).
- `ensure_schema()`: one transaction: `pg_advisory_xact_lock(TASKS_LOCK_KEY)`, then the `CREATE TABLE IF NOT EXISTS tasks` of design.md (Data); set `self._schema_ready = True` after commit; `add`, `list`, `ping` call it while the flag is false.
- `add()`: one transaction: advisory xact lock, `count(*)`, `TaskLimitReachedError` (rollback, nothing stored) at `>= max_tasks`, else `INSERT … RETURNING id, title, due_date, created_at`; `created_at.astimezone(UTC)`. `list()`: `ORDER BY created_at, id`. `ping()`: `SELECT 1`. Constant SQL with `%s` parameters only.
- `main.py`: `app.state.task_store = TaskStore.from_env()` (log `database_url_missing` when it is None); `lifespan` calls `app.state.task_store.ensure_schema()` and on `StorageUnavailableError` logs `task_storage_unavailable` and continues; `/ready` returns `200 {"status": "ready"}` after `ping()`, else `JSONResponse(503, {"status": "unavailable"})`. `/health`, `/ping`, `/metrics` unchanged.
- `tests/conftest.py`: the fixtures `postgres_url`, `database_url`, `task_store`, `client`, `contract_send` exactly as design.md (Test fixtures) states. If the acceptance commit already defined some of them, keep those and add only the missing ones.
- `tests/test_task_store.py`: rewrite against `task_store`/`database_url`: ids increase and survive a new `TaskStore` on the same database; order by creation; `created_at` UTC-aware and identical in `add` and `list`; schema created on first use and `ensure_schema` idempotent; limit with `max_tasks=3` raises and stores nothing; concurrent `add` from two `TaskStore` objects in threads with `max_tasks=5` stores exactly 5; `TaskStore(None)` and a refused port raise `StorageUnavailableError`.
- `tests/test_tasks_api.py`: replace the `_fresh_store` fixture by the conftest `client`/`task_store` (409 case: `app.state.task_store = TaskStore(database_url, max_tasks=1)`); assertions unchanged.

**Done when:** the acceptance tests for AC-002.1 to AC-002.4 and AC-002.7, the `/ready` parts of AC-002.5 and AC-002.6, `tests/test_task_store.py`, `tests/test_tasks_api.py`, `tests/test_health.py` and `tests/test_contract.py` pass, and `devbox run quality` and `devbox run bandit` are clean. The `503` answers of `/tasks` need t3.

## t3 — Answer 503 on storage outage and refuse NUL in titles

**Files:** src/taskboard54_api/tasks_api.py, tests/test_tasks_api_storage.py
**Covers:** AC-002.5, AC-002.6, AC-002.7
**Goal:** `POST`/`GET /tasks` answer `503 {"detail": "Task storage is unavailable"}` whenever the store cannot reach the database, and recover on the next request; a title the database cannot store is refused as invalid.

**Implementation notes:**
- In both routes catch `StorageUnavailableError` → log `task_storage_unavailable` (structlog, `error=type(exc).__name__`, no URL) and raise `HTTPException(503, detail="Task storage is unavailable")`; keep the `409` mapping as is.
- `TaskCreate._title_not_blank`: also raise `ValueError` when `"\x00" in value` (→ `422` `value_error` on `title`).
- Validation stays before storage: FastAPI validates the body before the handler runs, so an invalid body at an unreachable database still gets `422`.
- `tests/test_tasks_api_storage.py`: `TaskStore(None)` → both routes `503` with the exact body; an `OutageProxy` in front of `database_url`: cut → `503` on both routes and on `/ready`, nothing stored; restore → `201`/`200` without a new store; a held `pg_advisory_lock(TASKS_LOCK_KEY)` (fixture connection, released in `finally`) → `POST` `503` within ~6 s; a NUL title → `422` on `title`.

**Done when:** the acceptance tests for AC-002.5, AC-002.6 and AC-002.7 and `tests/test_tasks_api_storage.py` pass, the whole suite passes with `devbox run test`, and `devbox run quality` is clean.
