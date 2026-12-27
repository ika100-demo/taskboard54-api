# ADR-001: Postgres task storage

**Status:** Proposed (2026-12-27)

## Context

<!-- why a decision is needed: the forces and constraints -->

## Decision

Tasks are stored in Postgres via sync psycopg 3 with one connection per call; tests run against a real Postgres (testcontainers, or TEST_DATABASE_URL)

## Consequences

<!-- what becomes easier or harder, what a later change must keep -->
