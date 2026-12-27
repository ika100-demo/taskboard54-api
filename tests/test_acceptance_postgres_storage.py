"""Acceptance tests for spec 002: tasks stored in Postgres instead of process memory."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from scripts.outage_proxy import OutageProxy
from taskboard54_api.main import app
from taskboard54_api.task_store import TaskStore

UNAVAILABLE = {"detail": "Task storage is unavailable"}
TASKS_LOCK_KEY = 5_400_201


@pytest.fixture()
def api(database_url: str) -> Iterator[TestClient]:
    """A TestClient (no lifespan) whose app uses a TaskStore on the empty test database."""
    previous = app.state.task_store
    app.state.task_store = TaskStore(database_url)  # type: ignore[arg-type]
    try:
        yield TestClient(app)
    finally:
        app.state.task_store = previous


@pytest.fixture()
def db_proxy(database_url: str) -> Iterator[OutageProxy]:
    with OutageProxy.for_url(database_url) as proxy:
        yield proxy


@pytest.fixture()
def proxied_api(db_proxy: OutageProxy, database_url: str) -> Iterator[TestClient]:
    """The app on a TaskStore reaching the database through the outage proxy."""
    _create_table(database_url)
    previous = app.state.task_store
    app.state.task_store = TaskStore(db_proxy.url)  # type: ignore[arg-type]
    try:
        yield TestClient(app)
    finally:
        app.state.task_store = previous


DDL = """
CREATE TABLE IF NOT EXISTS tasks (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title      TEXT        NOT NULL,
    due_date   DATE        NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
)
"""


def _create_table(url: str) -> None:
    """The documented table, for set-up that must not depend on the code under test."""
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(DDL)  # type: ignore[arg-type]


def _post(client: TestClient, body: Any) -> Any:
    return client.post("/tasks", json=body)


def _count(url: str) -> int:
    with psycopg.connect(url, autocommit=True) as conn:
        table = conn.execute("SELECT to_regclass('public.tasks')").fetchone()
        assert table is not None and table[0] is not None, "the service created no tasks table"
        row = conn.execute("SELECT count(*) FROM tasks").fetchone()
    assert row is not None
    return int(row[0])


def _fill(url: str, n: int) -> None:
    _create_table(url)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO tasks (title) SELECT 'bulk ' || g FROM generate_series(1, %s) g", (n,)
        )


def test_service_creates_its_table_on_an_empty_database(database_url: str) -> None:  # AC-002.1
    previous = app.state.task_store
    app.state.task_store = TaskStore(database_url)  # type: ignore[arg-type]
    try:
        with TestClient(app) as started:
            response = started.get("/tasks")
            assert response.status_code == 200
            assert response.json() == []
    finally:
        app.state.task_store = previous
    with psycopg.connect(database_url, autocommit=True) as conn:
        row = conn.execute("SELECT to_regclass('public.tasks')").fetchone()
    assert row is not None and row[0] is not None


def test_ready_is_200_on_an_empty_database(database_url: str) -> None:  # AC-002.1
    previous = app.state.task_store
    app.state.task_store = TaskStore(database_url)  # type: ignore[arg-type]
    try:
        with TestClient(app) as started:
            response = started.get("/ready")
            assert response.status_code == 200
            assert response.json() == {"status": "ready"}
    finally:
        app.state.task_store = previous
    with psycopg.connect(database_url, autocommit=True) as conn:
        row = conn.execute("SELECT to_regclass('public.tasks')").fetchone()
    assert row is not None and row[0] is not None


def test_tasks_survive_a_restart(api: TestClient, database_url: str) -> None:  # AC-002.2
    created = [
        _post(api, {"title": "first", "due_date": "2027-01-15"}).json(),
        _post(api, {"title": "second"}).json(),
        _post(api, {"title": "third", "due_date": "2027-03-01"}).json(),
    ]
    assert all("id" in c for c in created)
    app.state.task_store = TaskStore(database_url)  # type: ignore[arg-type]  # a restart
    with TestClient(app) as restarted:
        listed = restarted.get("/tasks")
        assert listed.status_code == 200
        assert listed.json() == created
        again = _post(restarted, {"title": "after restart"})
    assert again.status_code == 201
    assert again.json()["id"] > max(c["id"] for c in created)


def test_list_is_oldest_first_with_increasing_ids(api: TestClient) -> None:  # AC-002.3
    created = [_post(api, {"title": f"task {n}"}) for n in range(5)]
    assert [r.status_code for r in created] == [201] * 5
    bodies = [r.json() for r in created]
    ids = [b["id"] for b in bodies]
    assert all(isinstance(i, int) and i > 0 for i in ids)
    assert ids == sorted(set(ids))
    listed = api.get("/tasks")
    assert listed.status_code == 200
    assert listed.json() == bodies
    stamps = [b["created_at"] for b in listed.json()]
    assert stamps == sorted(stamps)
    assert all(set(b) == {"id", "title", "due_date", "created_at"} for b in bodies)
    assert all(b["created_at"].endswith("Z") for b in bodies)


def test_title_is_stored_exactly_as_sent(api: TestClient) -> None:  # AC-002.3
    title = "  padded \u00e4\u00f6 title  "
    created = _post(api, {"title": title, "due_date": "2020-02-29"})
    assert created.status_code == 201
    assert api.get("/tasks").json() == [created.json()]
    assert created.json()["title"] == title


def test_task_created_on_one_instance_is_listed_by_the_other(  # AC-002.4
    database_url: str,
) -> None:
    previous = app.state.task_store
    try:
        app.state.task_store = TaskStore(database_url)  # type: ignore[arg-type]
        created = _post(TestClient(app), {"title": "shared", "due_date": "2027-05-01"})
        assert created.status_code == 201
        app.state.task_store = TaskStore(database_url)  # type: ignore[arg-type]  # instance B
        listed = TestClient(app).get("/tasks")
    finally:
        app.state.task_store = previous
    assert listed.status_code == 200
    assert created.json() in listed.json()


def test_storage_unavailable_while_database_is_cut(  # AC-002.5
    proxied_api: TestClient, db_proxy: OutageProxy, database_url: str
) -> None:
    assert _post(proxied_api, {"title": "before"}).status_code == 201
    db_proxy.cut()
    created = _post(proxied_api, {"title": "during"})
    assert created.status_code == 503
    assert created.json() == UNAVAILABLE
    listed = proxied_api.get("/tasks")
    assert listed.status_code == 503
    assert listed.json() == UNAVAILABLE
    assert proxied_api.get("/ready").status_code == 503
    assert proxied_api.get("/health").status_code == 200
    assert _count(database_url) == 1


def test_missing_database_url_answers_503() -> None:  # AC-002.5
    previous = app.state.task_store
    app.state.task_store = TaskStore(None)  # type: ignore[arg-type]
    try:
        client = TestClient(app)
        assert client.get("/tasks").status_code == 503
        assert _post(client, {"title": "x"}).json() == UNAVAILABLE
        assert client.get("/ready").status_code == 503
    finally:
        app.state.task_store = previous


def test_503_when_database_does_not_answer_within_5_seconds(  # AC-002.5
    api: TestClient, database_url: str
) -> None:
    _create_table(database_url)
    holder = psycopg.connect(database_url, autocommit=True)
    try:
        holder.execute("SELECT pg_advisory_lock(%s)", (TASKS_LOCK_KEY,))
        started = time.monotonic()
        response = _post(api, {"title": "blocked"})
        elapsed = time.monotonic() - started
    finally:
        holder.close()
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE
    assert elapsed < 9
    assert _count(database_url) == 0


@pytest.fixture()
def silent_db_url(database_url: str) -> Iterator[str]:
    """A URL to a socket that accepts connections and never replies (a hung database)."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)
    accepted: list[socket.socket] = []
    stop = threading.Event()

    def accept_and_stay_silent() -> None:
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                client, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            accepted.append(client)

    thread = threading.Thread(target=accept_and_stay_silent, daemon=True)
    thread.start()
    parts = urlsplit(database_url)
    userinfo = parts.netloc.rpartition("@")[0]
    port = listener.getsockname()[1]
    netloc = f"{userinfo}@127.0.0.1:{port}" if userinfo else f"127.0.0.1:{port}"
    try:
        yield urlunsplit(parts._replace(netloc=netloc))
    finally:
        stop.set()
        thread.join(timeout=5)
        listener.close()
        for client in accepted:
            client.close()


@pytest.fixture()
def hung_api(silent_db_url: str) -> Iterator[TestClient]:
    previous = app.state.task_store
    app.state.task_store = TaskStore(silent_db_url)  # type: ignore[arg-type]
    try:
        yield TestClient(app)
    finally:
        app.state.task_store = previous


def test_get_tasks_503_when_database_accepts_but_never_answers(  # AC-002.5
    hung_api: TestClient,
) -> None:
    started = time.monotonic()
    response = hung_api.get("/tasks")
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE
    assert elapsed < 9


def test_post_tasks_503_when_database_accepts_but_never_answers(  # AC-002.5
    hung_api: TestClient,
) -> None:
    started = time.monotonic()
    response = _post(hung_api, {"title": "hung"})
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.json() == UNAVAILABLE
    assert elapsed < 9


def test_ready_503_when_database_accepts_but_never_answers(  # AC-002.5
    hung_api: TestClient,
) -> None:
    started = time.monotonic()
    response = hung_api.get("/ready")
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert elapsed < 9
    assert hung_api.get("/health").status_code == 200


def test_service_recovers_when_the_database_is_back(  # AC-002.6
    proxied_api: TestClient, db_proxy: OutageProxy
) -> None:
    before = _post(proxied_api, {"title": "before"})
    assert before.status_code == 201
    db_proxy.cut()
    assert proxied_api.get("/ready").status_code == 503
    assert proxied_api.get("/tasks").status_code == 503
    db_proxy.restore()
    ready = proxied_api.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}
    after = _post(proxied_api, {"title": "after"})
    assert after.status_code == 201
    listed = proxied_api.get("/tasks")
    assert listed.status_code == 200
    assert listed.json() == [before.json(), after.json()]


def test_service_started_during_an_outage_recovers(  # AC-002.6
    db_proxy: OutageProxy,
) -> None:
    db_proxy.cut()
    previous = app.state.task_store
    app.state.task_store = TaskStore(db_proxy.url)  # type: ignore[arg-type]
    try:
        with TestClient(app) as started:
            assert started.get("/ready").status_code == 503
            db_proxy.restore()
            assert started.get("/ready").status_code == 200
            assert _post(started, {"title": "late"}).status_code == 201
            assert len(started.get("/tasks").json()) == 1
    finally:
        app.state.task_store = previous


@pytest.mark.parametrize(
    ("body", "field", "error_type"),
    [
        ({}, "title", "missing"),
        ({"title": 123}, "title", "string_type"),
        ({"title": ""}, "title", "string_too_short"),
        ({"title": "   "}, "title", "value_error"),
        ({"title": "x" * 201}, "title", "string_too_long"),
        ({"title": "ok", "due_date": "2027-02-30"}, "due_date", "value_error"),
        ({"title": "ok", "due_date": "15.01.2027"}, "due_date", "value_error"),
    ],
    ids=["missing", "not-string", "empty", "whitespace", "too-long", "bad-date", "bad-format"],
)
def test_invalid_input_is_422_and_stores_nothing(  # AC-002.7
    api: TestClient, database_url: str, body: dict[str, Any], field: str, error_type: str
) -> None:
    response = _post(api, body)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert [item["loc"][-1] for item in detail] == [field]
    assert [item["type"] for item in detail] == [error_type]
    assert api.get("/tasks").json() == []
    assert _count(database_url) == 0


def test_invalid_input_is_422_even_while_database_is_down(  # AC-002.7
    proxied_api: TestClient, db_proxy: OutageProxy
) -> None:
    db_proxy.cut()
    assert proxied_api.get("/tasks").status_code == 503  # the outage is in effect
    response = _post(proxied_api, {"title": ""})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "title"


def test_limit_of_1000_in_the_database_gives_409(  # AC-002.7
    api: TestClient, database_url: str
) -> None:
    _fill(database_url, 999)
    last = _post(api, {"title": "the 1000th"})
    assert last.status_code == 201
    over = _post(api, {"title": "one too many"})
    assert over.status_code == 409
    assert over.json() == {"detail": "Task limit of 1000 reached"}
    assert _post(api, {"title": ""}).status_code == 422
    assert _count(database_url) == 1000


def test_two_instances_creating_at_once_cannot_exceed_1000(  # AC-002.7
    database_url: str,
) -> None:
    from taskboard54_api.task_store import TaskLimitReachedError

    _fill(database_url, 999)
    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def create(store: TaskStore, title: str) -> None:
        barrier.wait()
        try:
            store.add(title, None)
            outcomes.append("created")
        except TaskLimitReachedError:
            outcomes.append("limit")

    threads = [
        threading.Thread(target=create, args=(TaskStore(database_url), f"racer {n}"))  # type: ignore[arg-type]
        for n in range(2)
    ]
    # Hold the insert lock so both threads are started and waiting before either
    # counts; without the advisory lock both would see 999 rows and insert.
    holder = psycopg.connect(database_url, autocommit=True)
    try:
        holder.execute("SELECT pg_advisory_lock(%s)", (TASKS_LOCK_KEY,))
        for t in threads:
            t.start()
        time.sleep(1.5)
    finally:
        holder.close()  # ends the session and releases the lock
    for t in threads:
        t.join(timeout=30)
    assert sorted(outcomes) == ["created", "limit"]
    assert _count(database_url) == 1000
