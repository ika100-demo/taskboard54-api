# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-postgres-task-storage.md) | Tasks are stored in Postgres via sync psycopg 3 with one connection per call; tests run against a real Postgres (testcontainers, or TEST_DATABASE_URL) |
