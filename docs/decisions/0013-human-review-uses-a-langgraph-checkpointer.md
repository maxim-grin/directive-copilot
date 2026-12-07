# 0013: Human review uses a LangGraph checkpointer

Status: Accepted
Date: 2026-12-07

## Context

A run held for review must stop mid-graph and resume days later, after
restarts and deploys, on whichever pod the reviewer reaches. `runs` already
stores the draft and grade, but not the graph's own state.

Rejected: resuming from the `runs` row alone. It rebuilds graph state by hand
from columns, so every new state field needs matching columns and resume code
that nothing checks against the graph.

## Decision

- The graph is compiled with a Postgres checkpointer (`PostgresSaver`, from
  `langgraph-checkpoint-postgres`); a held run is resumed from its checkpoint.
- The library owns the checkpoint tables' schema. We do not write them in
  migrations; `setup()` creates and updates them.
- Revision 0006 and `copilot.migrate` both call `setup_checkpointer`, so a
  bare `alembic upgrade` and the migration Job give the same tables, and a
  library upgrade is applied on the next run. `setup()` is idempotent.
- 0006's downgrade keeps the tables: they hold paused runs.

## Consequences

- `langgraph-checkpoint-postgres` and `psycopg-pool` join the image.
- The checkpoint tables' version is the library's, not Alembic's; a rollback
  to older code leaves newer library tables in place.
- Revisit if checkpoint rows grow faster than runs are resolved: nothing
  prunes them yet.
