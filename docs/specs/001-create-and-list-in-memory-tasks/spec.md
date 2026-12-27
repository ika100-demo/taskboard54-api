---
spec_id: 001-create-and-list-in-memory-tasks
title: Create and list in-memory tasks
status: done
priority: P1
shape: service-python
---

# 001 — Create and list in-memory tasks

## Problem

The task API so far answers only health and readiness checks; a caller has no way to record a task or see the tasks recorded. Users of the task board need the most basic task workflow: write a task down with a title and, if it has one, a due date, and then see all tasks. Tasks are kept in the service's memory, so this works without a database.

## Stories

As an API caller, I want to create a task with a title and an optional due date, so that I can record what needs doing and by when.

As an API caller, I want to list all tasks, so that I can see what has been recorded.

## Acceptance criteria

- **AC-001.1** Given a running service, when a caller sends `POST /tasks` with JSON `{"title": "Buy milk", "due_date": "2027-01-15"}`, then the response is `201` with a JSON object holding `id` (a positive integer), `title` `"Buy milk"`, `due_date` `"2027-01-15"` and `created_at` (an ISO 8601 UTC timestamp). (smoke)
- **AC-001.2** Given a running service, when a caller sends `POST /tasks` with only `{"title": "Call Bob"}` or with `"due_date": null`, then the response is `201` and the returned task has `due_date` `null`. (smoke)
- ~~**AC-001.3**~~ superseded by AC-002.3 on 2026-12-27: Given tasks were created, when a caller sends `GET /tasks`, then the response is `200` with a JSON array of every created task, each with `id`, `title`, `due_date` and `created_at` as returned at creation, ordered by creation, oldest first; each new task gets an `id` one higher than the previous one, starting at 1. (smoke)
- **AC-001.4** Given a freshly started service with no tasks created, when a caller sends `GET /tasks`, then the response is `200` with an empty JSON array `[]`.
- **AC-001.5** Given a running service, when a caller sends `POST /tasks` with the title missing, not a string, empty, only whitespace, or longer than 200 characters, then the response is `422` naming the `title` field, and a following `GET /tasks` does not contain a new task.
- **AC-001.6** Given a running service, when a caller sends `POST /tasks` with a `due_date` that is not a calendar date in the form `YYYY-MM-DD` (for example `"2027-02-30"`, `"15.01.2027"` or `"2027-01-15T10:00:00"`), then the response is `422` naming the `due_date` field, and no task is stored.
- **AC-001.7** Given 1000 tasks are stored, when a caller sends a valid `POST /tasks`, then the response is `409` with a `detail` message saying the task limit of 1000 is reached, and the list still holds 1000 tasks.
- ~~**AC-001.8**~~ superseded by AC-002.2 on 2026-12-27: Given tasks were created, when the service restarts, then `GET /tasks` returns `[]` and the next created task gets `id` 1.

## Non-goals

- Persistence beyond the life of the process (no database, no file storage).
- Reading, updating, completing or deleting a single task.
- Filtering, sorting options, or pagination of the list.
- Sharing tasks between several running instances of the service.
- Authentication, users, or per-user task lists: anyone who can reach the service may create and list tasks (decided 2026-12-27).

## Assumptions

- **A1** Endpoints are `POST /tasks` and `GET /tasks` at the service root (other option: a versioned prefix such as `/api/v1/tasks`; affects AC-001.1–AC-001.7).
- **A2** Task ids are sequential integers starting at 1 per process (other option: random UUID strings; affects AC-001.1, AC-001.3, AC-001.8).
- **A3** The title is required, 1 to 200 characters, and must contain a non-whitespace character; it is stored exactly as sent (other option: trimmed, or a different maximum length; affects AC-001.5).
- **A4** `due_date` is a date without time in ISO form `YYYY-MM-DD`; past dates are accepted (other option: a full timestamp, or reject past dates; affects AC-001.1, AC-001.6).
- **A5** Each task carries a server-set `created_at` timestamp in UTC (other option: no timestamp; affects AC-001.1, AC-001.3).
- **A6** The list is ordered by creation, oldest first, and returned whole as a bare JSON array (other option: newest first, or sorted by due date; affects AC-001.3).
- **A7** Invalid input answers with the framework's standard `422` validation error body (other option: `400` with a custom error shape; affects AC-001.5, AC-001.6).
- **A8** The store holds at most 1000 tasks and refuses more with `409`, so that the publicly reachable service cannot be made to run out of memory (other option: no limit, or a different limit / status `507`; affects AC-001.7).
- **A9** Tasks are lost on restart, and the service is expected to run as one instance; with more than one instance each keeps its own separate list (other option: shared storage, out of scope here; affects AC-001.3, AC-001.8).
- **A10** Unknown extra fields in the create request are ignored (other option: reject them with `422`; affects AC-001.1).

## Open questions

- ~~May anyone who can reach the service create and list tasks without authentication? (suggested: yes, no authentication for this in-memory version; affects AC-001.1–AC-001.7)~~ Answered 2026-12-27: yes, no authentication; recorded under Non-goals.

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-27 created
- 2026-12-27 priority P1 proposed: P1: normal bug or feature
- 2026-12-27 open question answered: no authentication (non-goal); criteria unchanged
- 2026-12-27 approved
- 2026-12-27 building
- 2026-12-27 done
- 2026-12-27 AC-001.8 superseded by AC-002.2
- 2026-12-27 AC-001.3 superseded by AC-002.3
