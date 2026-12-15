# 0021: Evals run from a working tree

Status: Accepted
Date: 2026-12-15

## Context

Evals measure whether a change to retrieval, the prompt or a model helps, before
it merges. They need the stored chunks and the gateway, which are in the cluster.
A cluster Job can only run a released image, so measuring a change would mean
releasing it first.

Nothing has been measured yet. An ask costs about $0.0006 plus one more judge
call, so 20 cases asked three times should cost $0.05 to $0.10.

## Decision

1. `make eval` runs on the operator's workstation, from a checkout of the code
   being measured, through `kubectl port-forward` to the cluster's Postgres and
   LiteLLM. It asks through the app's own pipeline, with the homelab's settings.
2. It writes nothing to the app's database: runs and review state stay in memory,
   and the connection itself refuses writes. A run is saved as a file under
   `evals/results/`; only the baseline's are committed.
3. The `judge` alias marks every run, whatever judge the app uses, so a run with
   another judge in the app stays comparable.
4. An outage is never scored as a wrong answer. A run that had one is incomplete
   and cannot be compared.
5. A comparison shows counts and names what differed. It says nothing about better
   or worse; the rule for that is written from two baseline runs on the same code.

## Consequences

- A parser or chunking change cannot be measured before it is deployed and the
  directives are ingested again, because the stored chunks come from the last
  ingest.
- CI cannot run evals, so nothing stops a merge that lowers the scores. Someone
  has to ask for a run.
- The marker is the model family that also judges live answers, so their mistakes
  can agree. The judge inputs are saved, to try other judges on the same answers.
- Revisit when evals have to run unattended, or against an environment the
  workstation cannot reach.
