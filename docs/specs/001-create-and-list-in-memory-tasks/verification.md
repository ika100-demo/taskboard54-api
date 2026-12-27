# Verification — 001 Create and list in-memory tasks

**Result:** pass
**Commit:** b8093c0 · **Base:** 08a170a · **Trace:** 8/8 criteria named by tests

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/test_acceptance_tasks.py::test_create_task_with_due_date`, `::test_unknown_fields_are_ignored`; smoke `tests/test_smoke_tasks.py::test_smoke_create_task_with_due_date` | `src/taskboard54_api/tasks_api.py:55-61`, `src/taskboard54_api/task_store.py:31-42`, `src/taskboard54_api/main.py:26-27` | asserts 201, positive int `id`, exact `title`/`due_date`, ISO 8601 `created_at` with zero UTC offset |
| AC-001.2 | met | `tests/test_acceptance_tasks.py::test_create_task_without_due_date`, `::test_create_task_with_null_due_date`; smoke `test_smoke_create_task_without_due_date` | `src/taskboard54_api/tasks_api.py:26,38-39` | both omitted and explicit `null` give 201 and `due_date` `null` |
| AC-001.3 | met | `tests/test_acceptance_tasks.py::test_list_returns_created_tasks_oldest_first`; smoke `test_smoke_created_task_is_listed`, `test_smoke_list_tasks_read_only` | `src/taskboard54_api/tasks_api.py:64-69`, `src/taskboard54_api/task_store.py:36,44-46` | ids `[1,2,3]`, `GET /tasks` equals the three 201 bodies in order |
| AC-001.4 | met | `tests/test_acceptance_tasks.py::test_list_empty_on_fresh_service` | `src/taskboard54_api/main.py:26`, `src/taskboard54_api/task_store.py:28` | fresh store simulated via `app.state.task_store = TaskStore()` per design decision |
| AC-001.5 | met | `tests/test_acceptance_tasks.py::test_invalid_title_is_rejected` (missing, not-string, null, empty, whitespace, too-long), `::test_title_of_200_chars_is_accepted` | `src/taskboard54_api/tasks_api.py:25,28-33` | asserts 422, `title` in error `loc`, following list `[]`; 200-char boundary accepted |
| AC-001.6 | met | `tests/test_acceptance_tasks.py::test_invalid_due_date_is_rejected` (`2027-02-30`, `15.01.2027`, `2027-01-15T10:00:00`) | `src/taskboard54_api/tasks_api.py:16,35-42` | asserts 422, `due_date` in `loc`, list `[]`; unit test also refuses an integer timestamp |
| AC-001.7 | met | `tests/test_acceptance_tasks.py::test_task_limit_of_1000` | `src/taskboard54_api/task_store.py:10,33-34`, `src/taskboard54_api/tasks_api.py:59-60` | 1000 created, 1001st gives 409 with `detail` naming the limit and 1000, list length stays 1000 |
| AC-001.8 | met | `tests/test_acceptance_tasks.py::test_restart_loses_tasks_and_restarts_ids` | `src/taskboard54_api/task_store.py:26-29,36`, `src/taskboard54_api/main.py:26` | restart simulated with a fresh `TaskStore` (design decision); list `[]`, next id 1 |

## Non-goals

No persistence, no single-task read/update/delete, no filtering, sorting options or pagination, no shared storage, no authentication. Only `POST /tasks` and `GET /tasks` were added; probes, `/ping`, `/metrics` unchanged. No template-owned layout touched. ✔

## Deviations from the plan

- `tests/test_acceptance_tasks.py` and `tests/test_smoke_tasks.py` are in no task's `files`; acceptable: they are the acceptance and smoke tests written from the criteria before the tasks (test phase commits 91b7720, 827e6dc, 365e542).
- Both tasks t1, t2 have `done: true`.
- Minor: the 409 message uses the module constant `MAX_TASKS`, not the store's `max_tasks` (`src/taskboard54_api/tasks_api.py:60`), so a store built with another limit still reports 1000 (seen in `tests/test_tasks_api.py::test_limit_conflict_body`). Acceptable: matches the plan's implementation note and the contract; production uses 1000.

## Contract

Matches `design.md`: routes at root, native 422 body with `loc` naming the field and the listed error `type`s (`tests/test_tasks_api.py::test_invalid_body_error_type_and_loc`), `created_at` ending in `Z` (`::test_created_at_ends_in_z`), 409 body `{"detail": "Task limit of 1000 reached"}`, limit checked after validation (422 at the limit). Store lock as designed (`src/taskboard54_api/task_store.py:29-46`). ✔

## Mutation check (report only)

16 of 20 mutants of the changed code were caught by the acceptance tests (80 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/taskboard54_api/task_store.py:13 True → False`
- `src/taskboard54_api/tasks_api.py:40 or → and`
- `src/taskboard54_api/tasks_api.py:25 True → False`
- `src/taskboard54_api/tasks_api.py:25 1 → 2`
