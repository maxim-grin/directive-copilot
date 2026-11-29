# 0009: Migrations run as a separate command, never at app start

Status: Accepted
Date: 2026-11-29

## Context

A release changes the schema while the previous release is still serving,
and a rollback puts older code in front of a newer schema. On a first deploy
the database may not exist yet. The same image runs the app and the
migration, on the homelab and on Azure.

Rejected:

- An init container in the app pod: fewest parts, but it runs once per pod
  and a failure shows only on the pod.
- An ArgoCD pre-sync hook: on a first deploy it runs before Postgres exists.

## Decision

- Migrations run as their own command, `python -m copilot.migrate`. The app
  never runs them at start.
- The homelab runs it as an ArgoCD `Sync` hook Job (ADR 0037 in the
  [homelab repo](https://github.com/maxim-grin/homelab)). Azure runs it as a
  Job.
- Every migration works with the previous release's code: add first, remove a
  release later.
- A database at a revision the image does not have is not a failure: the
  command logs a warning, changes nothing and exits 0, so a rollback works.
- Committed revisions are immutable, and there is one head.

## Consequences

- Each deployment target must run the command on every release; starting the
  app does not bring the schema up to date.
- A wrongly old image deploys too, with only that warning to show it.
- A removal or rename takes at least two releases.
- Rolling back more than one release is outside the add-first rule.
- Revisit if a change cannot be split into an add and a later removal.
