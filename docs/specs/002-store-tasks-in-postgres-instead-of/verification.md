# Verification — 002 Store tasks in Postgres instead of process memory

**Result:** pass
**Commit:** 1f76000 · **Base:** 15c77fa · **Trace:** 7/7 criteria named by tests (`tests/test_acceptance_postgres_storage.py`) · **Cycle:** 2

RESULT: pass

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-002.1 | met | `tests/test_acceptance_postgres_storage.py::test_service_creates_its_table_on_an_empty_database`, `::test_ready_is_200_on_an_empty_database` | `src/taskboard54_api/main.py:31-38`, `src/taskboard54_api/task_store.py:81-85` | startup via `with TestClient(app)` runs the lifespan; asserts `200 []` and that `tasks` exists |
| AC-002.2 | met | `::test_tasks_survive_a_restart` | `src/taskboard54_api/task_store.py:91-108`, `:116-117` | new `TaskStore` on the same database; whole ordered list equal to the `201` bodies (id, title, due_date, created_at) |
| AC-002.3 | met | `::test_list_is_oldest_first_with_increasing_ids`, `::test_title_is_stored_exactly_as_sent` | `src/taskboard54_api/task_store.py:22-34` (identity id, `clock_timestamp()`, `ORDER BY created_at, id`), `src/taskboard54_api/tasks_api.py:75-83` | positive, strictly increasing ids; list equals creation bodies in order; exact key set; `Z` suffix |
| AC-002.4 | met | `::test_task_created_on_one_instance_is_listed_by_the_other` | `src/taskboard54_api/task_store.py:67-79` | two independent `TaskStore` objects sharing only the database |
| AC-002.5 | met | `::test_storage_unavailable_while_database_is_cut`, `::test_missing_database_url_answers_503`, `::test_503_when_database_does_not_answer_within_5_seconds`, `::test_get_tasks_503_when_database_accepts_but_never_answers`, `::test_post_tasks_503_when_database_accepts_but_never_answers`, `::test_ready_503_when_database_accepts_but_never_answers` | `src/taskboard54_api/task_store.py:15-19` (connect_timeout 3, statement_timeout 5000), `:67-79` (OperationalError/InterfaceError mapped to `StorageUnavailableError`), `:110-113` (`ping`), `src/taskboard54_api/tasks_api.py:59-80`, `src/taskboard54_api/main.py:61-69` | Unreachable branch: 503 + exact body on both routes, `/ready` 503, count unchanged. Non-answering branch (cycle-1 TEST LOOSER resolved): a socket that accepts and never replies now drives `GET /tasks` and `POST /tasks` to 503 with the exact `UNAVAILABLE` body and `GET /ready` to 503 (with `/health` 200), each bounded in time; the statement-timeout path keeps its advisory-lock test asserting 503 and row count 0, so "no task is stored" is asserted for the slow branch too |
| AC-002.6 | met | `::test_service_recovers_when_the_database_is_back`, `::test_service_started_during_an_outage_recovers` | `src/taskboard54_api/task_store.py:67-89` (connection per call, lazy schema), `src/taskboard54_api/main.py:61-69` | same store object after restore: `/ready` 200 `{"status":"ready"}`, POST 201, GET lists both tasks |
| AC-002.7 | met | `::test_invalid_input_is_422_and_stores_nothing` (7 cases), `::test_invalid_input_is_422_even_while_database_is_down`, `::test_limit_of_1000_in_the_database_gives_409`, `::test_two_instances_creating_at_once_cannot_exceed_1000` | `src/taskboard54_api/tasks_api.py:26-46`, `:64-72`; `src/taskboard54_api/task_store.py:91-102` (advisory xact lock, count, rollback) | field and `type` asserted per case, row count 0; exact 409 body, 1000 rows; the race holds the lock so both threads count after release: exactly one `created`, one `limit`, 1000 rows. The race asserts at store level (`TaskLimitReachedError`), the 409 mapping is asserted over HTTP in the limit test |

## Non-goals

The spec lists none. No template-owned layout (API only) or unrequested behaviour added; the NUL-title `422` is a design decision (design.md, Decisions).

## Deviations from the plan

- `tests/test_acceptance_tasks.py` changed in commit 2bf45e5 (t2 done) but is in no task's `files`: isolation fixture moved to the database `task_store`; the AC-001.8 restart test was removed. Acceptable: AC-001.8 is superseded by AC-002.2 (struck in `docs/specs/001-.../spec.md`), and the other spec-001 assertions are unchanged.
- `tests/test_acceptance_tasks.py::test_list_returns_created_tasks_oldest_first` still names the superseded AC-001.3 and asserts ids `[1, 2, 3]`; it passes only because `database_url` drops the table (identity restarts). Acceptable, but it should be retagged or relaxed to AC-002.3's "higher, gaps allowed" in a follow-up.
- `docs/adr/001-postgres-task-storage.md`, `docs/adr/README.md`, `docs/backlog.md`, `docs/specs/001-.../spec.md`, the contract copy and the spec/plan/design files are outside task `files`: process artifacts (ADR announced in design.md, supersession, index, `--from-plan` copy). Acceptable.
- `src/taskboard54_api/tasks_api.py:1` docstring still says "in-memory TaskStore". Cosmetic.
- All tasks t1–t4 `done: true`. No `ux.md`.
- Commit 1f76000 touches only `tests/test_acceptance_postgres_storage.py` (+81 lines, additions only). Acceptable.

## Contract

Matches design.md: 201/422/409 unchanged, 503 `{"detail": "Task storage is unavailable"}`, `/ready` 200 `{"status":"ready"}` / 503 `{"status":"unavailable"}`, `/health` untouched by the database. Contract copy `contract/001-persistent-tasks-in-postgres-and-task.json` is exercised through the `contract_send` override (`tests/conftest.py:63-75`).

## Tightened acceptance tests

| File | Reason | Asserts the criterion as written |
|---|---|---|
| `tests/test_acceptance_postgres_storage.py` | AC-002.5: the "does not answer within 5 seconds" branch only covered `POST /tasks` via a held advisory lock; added fixtures `silent_db_url` / `hung_api` (socket accepts, never replies) and 3 tests for `GET /tasks`, `POST /tasks` and `GET /ready`; no existing assertion changed | yes: 503 with the exact body on both task routes and 503 on `/ready` for the hang case; no assertion loosened |

## Unresolved test-review findings

| Test | Criterion | Finding |
|---|---|---|
| `tests/conftest.py` | AC-002.7 | design: `client` and `contract_send` fixtures are plan task t2 (conftest), built with the implementation. Resolved by the build: both exist as design.md (Test fixtures) states (`tests/conftest.py:52-75`); no effect on a verdict |

## Mutation check (report only)

6 of 20 mutants tested in 89 s (time budget of 90 s, `--budget`); the score covers the tested ones.

3 of 6 mutants of the changed code were caught by the acceptance tests (50 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/taskboard54_api/main.py:44 Is → IsNot`
- `src/taskboard54_api/task_store.py:16 5000 → 5001`
- `src/taskboard54_api/task_store.py:61 return value → None`
