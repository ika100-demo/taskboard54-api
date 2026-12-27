# Project notes

## Tests need a database

`devbox run test` (and `test-fast`) run against a real Postgres database:

- By default testcontainers starts `postgres:16-alpine`, so Docker must be running.
- Alternatively set `TEST_DATABASE_URL` to a disposable database; the tests drop its `tasks` table. On a self-hosted runner without Docker, set `TEST_DATABASE_URL`.
- The outage tests cut and restore the connection with `scripts/outage_proxy.py`.
