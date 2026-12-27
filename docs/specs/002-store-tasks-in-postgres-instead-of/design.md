# Design — 002 Store tasks in Postgres instead of process memory

## Decisions

- **Driver: psycopg 3 (`psycopg[binary]`), sync API.** The routes stay sync `def` endpoints in FastAPI's thread pool (as in 001), so a sync driver needs no async rewrite. The binary wheel bundles libpq, so the slim image needs no system package. No ORM: one table and three statements.
- **One connection per call, no pool.** `TaskStore` opens a fresh connection for every `add`, `list`, `ping` and `ensure_schema` and closes it at the end. This is how the system contract's "reconnects on the next request" is met (AC-002.6): there is no pooled connection that can go stale during an outage and no pool back-off delaying recovery, and a refused or timed-out connect fails within 3 s. At ≤ 1000 tasks and a demo load the connect cost (a few ms in-cluster) does not matter; a pool is a later change behind the same `TaskStore` interface.
- **Timeouts on every connection** (system contract, Timeouts): `connect_timeout=3` and `options="-c statement_timeout=5000 -c timezone=UTC"`. A statement waiting longer than 5 s (slow server, waiting on a lock) is cancelled by the server (`QueryCanceled`), which is mapped to `503` like a refused connection (AC-002.5).
- **Error mapping in one place.** `TaskStore` turns `psycopg.OperationalError` (connection refused/reset/timeout, `QueryCanceled`, `AdminShutdown`) and `psycopg.InterfaceError` into `StorageUnavailableError`; a missing `DATABASE_URL` raises it too. The router maps it to `503 {"detail": "Task storage is unavailable"}` and logs `task_storage_unavailable` (structlog, with the exception class name, never the URL). Any other database error is a bug and stays a `500`.
- **Limit and insert in one transaction, serialized across instances** with `pg_advisory_xact_lock(TASKS_LOCK_KEY)` (follows the spec's note): lock, `count(*)`, refuse with `TaskLimitReachedError` (rollback) or insert, commit. Two instances can therefore never exceed 1000 (AC-002.7), and inserts commit in id order.
- **Ids and order.** `id BIGINT GENERATED ALWAYS AS IDENTITY`: higher than every existing id, gaps allowed (AC-002.3). `created_at` defaults to `clock_timestamp()`, evaluated at insert time *after* the advisory lock, so `created_at` order equals id order (with `now()` a transaction that waited for the lock would get an earlier time but a higher id). `GET /tasks` orders by `created_at, id`.
- **Schema created by the service itself** (AC-002.1): `CREATE TABLE IF NOT EXISTS` under the same advisory lock (two instances starting together would otherwise race on `pg_type`). It runs once at startup (FastAPI lifespan, best effort: an unreachable database is logged and the service starts anyway, not ready) and lazily before the first `add`/`list`/`ping` of a `TaskStore` until it succeeded once, so a service started during an outage creates the table when the database comes back (AC-002.6). No migration tool for one table; the first schema change after this one brings one (Alembic), in its own spec.
- **Configuration:** only `DATABASE_URL` (a libpq URL, `postgresql://<host>:5432/<db>`), injected by the system's `uses: postgres`. The `PG*` variables the system also sets are not read. Unset or empty: the service starts, `/ready` is `503` and both endpoints answer `503` (logged once at startup as `database_url_missing`).
- **`/ready` checks the database** (`SELECT 1` via `ping()`): `200 {"status": "ready"}` or `503 {"status": "unavailable"}`. `/health` is unchanged and never touches the database, so liveness never restarts pods during an outage.
- **A title containing U+0000 is refused with `422` `value_error` on `title`.** Postgres `text` cannot hold a NUL character, so storing it "exactly as sent" is impossible; refusing it in validation keeps the promise for everything that is stored. Before this spec such a title was accepted; no client (the web UI's text input) can send it.
- **Tests run against a real Postgres**: `testcontainers` starts `postgres:16-alpine` once per test session (Docker is on `ubuntu-latest` CI runners and on developer machines that build the image), or the tests use `TEST_DATABASE_URL` when it is set (runners without Docker). No mock of the database: the criteria are about restarts, two instances and outages. Outage tests use `scripts/outage_proxy.py`.
- `TaskStore` keeps its name and module, now backed by Postgres; the in-memory implementation is removed (its criteria AC-001.3 and AC-001.8 are replaced by AC-002.3 and AC-002.2).
- ADR: the driver, connection-per-call and the testcontainers test database outlive this feature; to be recorded with `cplat adr add postgres-task-storage` (see the plan's report).

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard54_api/task_store.py` | `Task`, `TaskStore` on Postgres (schema, add with limit, list, ping), `MAX_TASKS`, `TaskLimitReachedError`, `StorageUnavailableError` | changed (rewritten) |
| `src/taskboard54_api/main.py` | `app.state.task_store = TaskStore.from_env()`, lifespan calls `ensure_schema()` best effort, `/ready` uses `ping()` | changed |
| `src/taskboard54_api/tasks_api.py` | maps `StorageUnavailableError` to `503`; NUL check in `TaskCreate.title` | changed |
| `tests/conftest.py` | test database fixtures (below), `client` on the test database, `contract_send` override | changed |

```python
# task_store.py
MAX_TASKS: Final = 1000
CONNECT_TIMEOUT_S: Final = 3
STATEMENT_TIMEOUT_MS: Final = 5000
TASKS_LOCK_KEY: Final = 5_400_201      # pg_advisory_xact_lock key for schema creation and inserts

@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due_date: date | None
    created_at: datetime                 # aware, tzinfo=datetime.UTC (converted with .astimezone(UTC))

class TaskLimitReachedError(Exception): ...
class StorageUnavailableError(Exception): ...

class TaskStore:
    def __init__(self, database_url: str | None, max_tasks: int = MAX_TASKS) -> None: ...  # no I/O
    @classmethod
    def from_env(cls) -> TaskStore: ...          # DATABASE_URL; unset or "" -> database_url=None
    def ensure_schema(self) -> None: ...         # idempotent; raises StorageUnavailableError
    def add(self, title: str, due_date: date | None) -> Task: ...
        # ensure schema once; BEGIN; SELECT pg_advisory_xact_lock(%s); SELECT count(*) FROM tasks;
        # >= max_tasks -> rollback, raise TaskLimitReachedError
        # INSERT INTO tasks (title, due_date) VALUES (%s, %s) RETURNING id, title, due_date, created_at; COMMIT
    def list(self) -> list[Task]: ...            # SELECT ... FROM tasks ORDER BY created_at, id
    def ping(self) -> None: ...                  # ensure schema once; SELECT 1
```

SQL is constant text with `%s` parameters only (bandit B608, no string building).

## Contract

The HTTP contract of 001 holds unchanged for `201`, `422` and `409` (spec, System context, Contract); this spec adds `503` and a database-backed `/ready`. Restated in full for the testers:

**`POST /tasks`** — body `{"title": str, "due_date": "YYYY-MM-DD" | null}`, unknown fields ignored.

| Status | Body | When |
|---|---|---|
| `201` | `{"id": int, "title": str, "due_date": "YYYY-MM-DD" \| null, "created_at": "<ISO 8601>Z"}` | stored; `id` > every existing id (gaps allowed); `created_at` set by the database, UTC, ending in `Z` (AC-002.3) |
| `422` | `{"detail": [{"type", "loc", "msg", "input"}]}` | `loc[-1]` is `title` or `due_date`; types as in 001 (`missing`, `string_type`, `string_too_short`, `string_too_long`, `value_error`); also `value_error` for a title containing U+0000. Validation runs before any database access, so a `422` is returned even while the database is down (AC-002.7) |
| `409` | `{"detail": "Task limit of 1000 reached"}` | 1000 rows in `tasks`, counted under the advisory lock (AC-002.7) |
| `503` | `{"detail": "Task storage is unavailable"}` | no `DATABASE_URL`, connect refused or not within 3 s, a statement not done within 5 s, the connection lost mid-transaction; nothing is stored (AC-002.5) |

**`GET /tasks`** — `200` JSON array of every task, ordered by `created_at`, then `id`, oldest first, each exactly as returned by its `201`; `[]` when the table is empty or was just created (AC-002.1, AC-002.3). `503` `{"detail": "Task storage is unavailable"}` as above (AC-002.5).

**`GET /ready`** — `200 {"status": "ready"}` when a connection and `SELECT 1` succeed (creating the table first if it does not exist yet); `503 {"status": "unavailable"}` otherwise (AC-002.5, AC-002.6). Each call tries anew, so it turns `200` on the first call after the database is back.

**`GET /health`** — `200 {"status": "ok"}` always, no database access.

Recovery (AC-002.6): no state survives a failed call; the first request after the database is reachable opens a new connection and succeeds, without a restart.

### Test fixtures (`tests/conftest.py`)

The acceptance and unit tests build on these; their names and behaviour are part of the contract for this repo's tests.

| Fixture | Scope | Gives |
|---|---|---|
| `postgres_url` | session | `TEST_DATABASE_URL` when set, else the libpq URL (`postgresql://…`, no driver suffix) of a `testcontainers.postgres.PostgresContainer("postgres:16-alpine")` started once; fails (not skips) with "the tests need Docker or TEST_DATABASE_URL" when neither works |
| `database_url` | function | `postgres_url` after `DROP TABLE IF EXISTS tasks`: every test starts on an empty database |
| `task_store` | function | `TaskStore(database_url)` |
| `client` | function | `TestClient(app)` with `app.state.task_store = task_store` (restored afterwards); no lifespan, so `with client:` runs the startup |
| `contract_send` | function | override of the contract plugin's fixture, sending through `client` |

How the tests express the criteria:

- *service start* (AC-002.1): `app.state.task_store = TaskStore(database_url)`, then `with TestClient(app) as c:`; the lifespan calls `app.state.task_store.ensure_schema()` (it never replaces the store).
- *restart* (AC-002.2): a new `TaskStore(database_url)` on `app.state.task_store` (or a second `with TestClient(app)`), same database.
- *two instances* (AC-002.4, AC-002.7): two `TaskStore(database_url)` objects, each used by its own app request path (or two threads calling `add`); they share nothing but the database.
- *outage* (AC-002.5, AC-002.6): `OutageProxy.for_url(database_url)` from `scripts/outage_proxy.py`, `TaskStore(proxy.url)`, `proxy.cut()` / `proxy.restore()`. *Does not answer within 5 s*: hold `pg_advisory_lock(TASKS_LOCK_KEY)` in a fixture-owned connection (released in `finally`) and `POST /tasks` → `503` after ~5 s.

## Data

Table `tasks`, created by `ensure_schema()`:

```sql
CREATE TABLE IF NOT EXISTS tasks (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title      TEXT        NOT NULL,
    due_date   DATE        NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
```

At most 1000 rows (enforced by the service, not a constraint). No data migration: tasks held in memory by the running 001 version are lost at the deploy that switches to the database, as they would be by any restart.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | unset → storage unavailable (`503`, not ready) | libpq URL of the task database, injected by the system (`uses: postgres`) |
| `TEST_DATABASE_URL` | unset → testcontainers | tests only: an existing, disposable Postgres database instead of a container |
