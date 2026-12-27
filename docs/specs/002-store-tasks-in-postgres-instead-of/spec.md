---
spec_id: 002-store-tasks-in-postgres-instead-of
title: Store tasks in Postgres instead of process memory
status: done
priority: P1
shape: service-python
parent: ika100-demo/taskboard54-gitops:001-persistent-tasks-in-postgres-and-task
---

# 002 — Store tasks in Postgres instead of process memory

## Problem

The task API keeps tasks in its process memory: every restart, redeploy or crash loses all tasks, and a second running instance would show a different list. The web UI is still the template's landing page, so the only way to see or record a task is to call the API by hand. People using the task board need their tasks to survive deploys and need a page where they can see and add tasks without tooling. Both are needed now because the system is being deployed regularly, and each deploy currently wipes the board.

## System context

Slice of the system plan `001-persistent-tasks-in-postgres-and-task` in `ika100-demo/taskboard54-gitops` for `taskboard54-api` (service-python). The system criteria and the contract below are binding: every criterion of this spec implements one of them and names it: `(system AC-<NNN>.<n>)`.

### System criteria

- **AC-001.1** Given tasks were created through `POST /tasks`, when every instance of the task API is restarted or redeployed, then `GET /tasks` returns the same tasks with unchanged `id`, `title`, `due_date` and `created_at`, oldest first, and the next created task gets an `id` higher than every existing task's `id`.
- **AC-001.2** Given the task API runs with 2 instances, when a task is created through one instance, then a `GET /tasks` answered by either instance contains that task.
- **AC-001.3** Given the database is unreachable, when a caller sends `POST /tasks` or `GET /tasks`, then the response is `503` with a `detail` message saying the task storage is unavailable, no task is created, and the API's readiness check `/ready` answers `503` until the database is reachable again, after which both endpoints work without a restart.
- **AC-001.8** Given the task API with storage in the database, when a caller sends `POST /tasks` with an invalid `title` or `due_date`, or more than 1000 tasks would be stored, then the response is `422` naming the field or `409` with the limit message exactly as before, and no task is stored. (guard)

### Contract

Provider: `taskboard54-api`. Consumer: `taskboard54-web` (server side only). Both endpoints are at the API's root, unauthenticated (A8), JSON in and out. In-cluster base URL: the value of `API_URL` (`http://taskboard54-api`).

**`POST /tasks`**

Request body (JSON object; unknown fields are ignored):

| Field | Type | Rule |
|---|---|---|
| `title` | string | required; 1 to 200 characters; at least one non-whitespace character; stored exactly as sent |
| `due_date` | string `YYYY-MM-DD` or `null` | optional, default `null`; a real calendar date; past dates allowed |

Responses:

- `201` — the created task:
  ```json
  {"id": 42, "title": "Buy milk", "due_date": "2027-01-15", "created_at": "2026-12-27T10:15:30.123456Z"}
  ```
  `id` is a positive integer higher than every existing task's `id`; gaps are allowed (A3). `created_at` is ISO 8601 UTC ending in `Z`, set by the server. `due_date` is `null` when omitted or sent as `null`.
- `422` — FastAPI's native validation body; nothing is stored:
  ```json
  {"detail": [{"type": "string_too_long", "loc": ["body", "title"], "msg": "<text>", "input": "<value>"}]}
  ```
  The field is the last element of `loc` (`title` or `due_date`). `type` per case: missing title `missing`; non-string title `string_type`; empty title `string_too_short`; longer than 200 `string_too_long`; whitespace only `value_error`; bad `due_date` `value_error`. Body validation runs before the limit and storage checks.
- `409` — 1000 tasks are already stored in the database; nothing is stored:
  ```json
  {"detail": "Task limit of 1000 reached"}
  ```
- `503` — the database is unreachable or did not answer in time; nothing is stored:
  ```json
  {"detail": "Task storage is unavailable"}
  ```

**`GET /tasks`**

- `200` — JSON array of every stored task, ordered by creation (`created_at`, then `id`), oldest first, each in the `201` shape with the values returned at creation; `[]` when there are none. No query parameters, no pagination.
- `503` — `{"detail": "Task storage is unavailable"}` as above.

**`GET /ready`** — `200` `{"status": "ready"}` when a database round trip succeeds, `503` otherwise. **`GET /health`** stays `200` regardless of the database.

**Web UI messages** (fixed English text, shown next to the form or in place of the list):

| Situation | Text |
|---|---|
| list empty | `No tasks yet` |
| task without due date | `No due date` |
| title empty or whitespace only (client check, or API `422` on `title` with `missing`/`string_too_short`/`value_error`) | `Title is required` |
| title longer than 200 (client check, or API `422` on `title` with `string_too_long`) | `Title must be at most 200 characters` |
| API `409` | `Task limit of 1000 reached` |
| list could not be fetched | `Tasks could not be loaded. Please try again later.` |
| create failed for any other reason | `The task could not be saved. Please try again.` |

No events.

### Rules

```yaml
rules:
  - id: title-required
    endpoint: POST /tasks
    field: title
    kind: required
    value: true
    code: missing
    provider: taskboard54-api
    consumers: [taskboard54-web]
  - id: title-min
    endpoint: POST /tasks
    field: title
    kind: min_length
    value: 1
    code: string_too_short
    provider: taskboard54-api
    consumers: [taskboard54-web]
  - id: title-max
    endpoint: POST /tasks
    field: title
    kind: max_length
    value: 200
    code: string_too_long
    provider: taskboard54-api
    consumers: [taskboard54-web]
```

Prose rules no tool checks: a title of only whitespace is refused (`value_error`); the web UI applies the same check (`title.trim() === ""`) but sends the title untrimmed. `due_date` must be a real calendar date in `YYYY-MM-DD`; the web UI's date picker (`<input type="date">`) only produces that form, and an empty picker is sent as `null`. At most 1000 tasks are stored; only the API checks this (`409`).

### Errors

`service-python` provider:

```yaml
errors:
  status: 422
  body: {list: detail, field: loc, rule: type, message: msg}
  unlisted: {message: "The task could not be saved. Please try again."}
  shown: {taskboard54-web: fixed}
```

The web UI never shows the API's `msg` or `detail` text; it maps the listed cases to the fixed messages above. Any response the contract does not list (`503`, other `5xx`, other `4xx`, a `422` on `due_date`, a body that is not the documented JSON) is treated as a failure: on `GET /tasks` the page shows `Tasks could not be loaded. Please try again later.`, on `POST /tasks` it shows `The task could not be saved. Please try again.`, keeps the entered values and adds nothing to the list. The web UI never retries a `POST` automatically, so a task is never created twice.

### Timeouts

- `taskboard54-web` → `GET /tasks`: 5 seconds total; on timeout or connection error the page renders with status `200` and the load-failure message. No retry within the request.
- `taskboard54-web` → `POST /tasks`: 5 seconds total; on timeout or connection error the save-failure message, entered values kept. No retry.
- `taskboard54-api` → Postgres: connect timeout 3 seconds and statement timeout 5 seconds; on either, or a refused connection, `POST`/`GET /tasks` answer `503` and `/ready` answers `503`. The connection pool reconnects on the next request, so the endpoints recover without a restart once the database is back.

### Contract rules

Copy: `contract/001-persistent-tasks-in-postgres-and-task.json`, from plan `001-persistent-tasks-in-postgres-and-task` at `ika100-demo/taskboard54-gitops@5af2d9b`. The repo's contract check reads it.

| Rule | Endpoint | Field | Kind | Value | Status | Code | Role |
|---|---|---|---|---|---|---|---|
| title-max | POST /tasks | title | max_length | 200 | 422 | string_too_long | provider |
| title-min | POST /tasks | title | min_length | 1 | 422 | string_too_short | provider |
| title-required | POST /tasks | title | required | True | 422 | missing | provider |

Errors: status 422; body `detail[]` of objects with `loc`, `type`, `msg`; the message shown: the provider's message at the field; responses the contract does not list: show "The task could not be saved. Please try again.".

### Provided by the system

The gitops part of this plan wires these for this repo; rely on them, do not ask for them again:

- resource `postgres`: env `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`
- replicas `2` in `dev`

### Notes for this repo

DATABASE_URL is injected by the gitops `uses: postgres`; GET /health stays 200 during a database outage
(liveness must not restart pods), only /ready reflects the database. The 409 limit check and the insert
run in one transaction serialized across instances (for example an advisory lock), so two instances
cannot exceed 1000.

## Stories

<!-- As a <persona>, I want <goal>, so that <benefit>. -->

## Acceptance criteria

- **AC-002.1** Given DATABASE_URL points to an empty Postgres database, when the service starts, then it creates its task table itself and GET /tasks answers 200 with [] (system AC-001.1)
- **AC-002.2** Given tasks were created through POST /tasks, when the service process is restarted against the same database, then GET /tasks returns the same tasks with unchanged id, title, due_date and created_at, oldest first (system AC-001.1) (replaces AC-001.8)
- **AC-002.3** Given tasks were created, when a caller sends GET /tasks, then the response is 200 with a JSON array of every stored task, each with id, title, due_date and created_at as returned at creation, ordered by creation, oldest first, and every new task gets a positive integer id higher than every existing task's id (gaps allowed) (system AC-001.1) (replaces AC-001.3)
- **AC-002.4** Given two service instances use the same database, when a task is created through one instance, then GET /tasks on the other instance contains that task (system AC-001.2)
- **AC-002.5** Given the database is unreachable or does not answer within 5 seconds, when a caller sends POST /tasks or GET /tasks, then the response is 503 with {"detail": "Task storage is unavailable"}, no task is stored, and GET /ready answers 503 (system AC-001.3)
- **AC-002.6** Given the database was unreachable, when it becomes reachable again, then GET /ready answers 200 and POST /tasks and GET /tasks work again without a restart of the service (system AC-001.3)
- **AC-002.7** Given storage in the database, when a caller sends POST /tasks with an invalid title or due_date, then the response is the unchanged 422 naming the field, and when 1000 tasks are stored in the database, even with creates arriving at two instances at once, a valid POST /tasks answers 409 {"detail": "Task limit of 1000 reached"}; in both cases no task is stored (system AC-001.8)

## Non-goals

## Assumptions

<!-- Spec 149: decisions taken by default, approved with the spec. One bullet each: - **A1** <the decision> (other option: <…>; affects AC-…). A revised one is struck through (~~…~~), never deleted. -->

## Open questions

<!-- Only what may not be decided by default (spec 149): security or access, money, destroying or migrating data, or a request too ambiguous to build. Approval is refused while any is open. Strike answered ones (~~…~~) and fold the answer into the criteria. -->

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-27 created from the system plan, with its criteria (spec 147)
- 2026-12-27 approved
- 2026-12-27 building
- 2026-12-27 done
