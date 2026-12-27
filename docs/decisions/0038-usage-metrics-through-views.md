# 0038: Usage metrics through views

Status: Accepted
Date: 2026-12-27

## Context

Grafana must show how many questions were held, how long answers take, what they
cost and whether users found them helpful, without ever reading what people asked
or what the app answered. Today that means reading `runs` and `llm_usage` by hand.

Measured, in Docker on the pinned
`pgvector/pgvector:0.8.7-pg16@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f`
image: a `-Fc` dump of a
database with a `metrics` view and `GRANT ... TO metrics_reader`, restored with
`pg_restore --exit-on-error` into a fresh server, fails without the role
(`role "metrics_reader" does not exist`, exit 1) and works with the role created
first. After the restore `rolconfig` was empty: a per-database dump carries neither
the role nor its settings. `make restore-check` repeats this.

Not measured: row counts, run durations and failure rates on the cluster. The kube
context was unavailable. The views will show them once deployed.

## Decision

1. Metrics are views in schema `metrics` (`metrics.runs`, `metrics.usage`), not
   copies of the data.
2. Role `metrics_reader` is `NOLOGIN`, `default_transaction_read_only = on`,
   `statement_timeout = '10s'`, with `USAGE` on the schema and `SELECT` on the views
   only. Nothing is granted on any table.
3. The views never expose a question, answer, quote, note, username or user id.
4. Migration 0009 creates the role and sets its settings with its own inlined
   statements. `copilot/metrics_role.sql` is the idempotent copy that the runbook
   runs before `pg_restore`; a test checks that both give the same settings.
5. `NOLOGIN` appears only in `CREATE ROLE`, run when the role is missing. No
   statement runs `ALTER ROLE ... NOLOGIN`, so the file is safe on the live server.
   `LOGIN` and the password are set by hand from Vault and do not survive a restore.
6. `cost_usd` is NULL when the cost is unknown (no usage, or any call with an
   unknown price); `cost_unknown` says so.
7. `held_reason` is the first that applies: quote check, supported below the
   threshold, no verdict, on topic. The threshold is the one stored with the run's
   grade.
8. This record covers all three PRs. Step times and passages are stored in
   migration 0010, with metrics saved in their own transaction so a metrics failure
   never costs the answer. Helpful votes go in table `run_votes` in the public
   schema with no grant to the reader; migration 0011 adds `helpful` and
   `helpful_reason` to `metrics.runs`. A recreated view gets its grant again.

## Consequences

- Views must be dropped and recreated to change, and each recreation must repeat
  the grant; the reader will be checked after migrations 0010 and 0011.
- A restore needs one extra documented step, and a person must set `LOGIN` and the
  password again.
- Grafana replaces the planned `/costs` page. Infrastructure cost stays planned.
- Revisit if a dashboard needs a field the views hide, if the views get slow on real
  row counts, or if the restore moves to a tool that carries roles.
