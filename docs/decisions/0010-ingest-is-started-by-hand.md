# 0010: Ingest is a Job started by hand; no deploy calls a model

Status: Accepted
Date: 2026-12-01

## Context

Ingest parses the PDFs in the image and embeds every chunk through the model
gateway: on the homelab, LiteLLM in front of Ollama on CPU. The two current
directives (060, 109 pages; 017, 413 pages) make 609 chunks. With the fake
embedder, on a development machine, a first run took 33 s; embedding speed on
the cluster has not been measured. The PDFs change only when the AER reissues
a directive.

Rejected:

- An ArgoCD `PostSync` hook: no hand step, but a gateway outage marks the
  sync failed.
- A plain Job in Git, renamed to run it again: each run is visible in Git, but
  needs a pull request.

## Decision

- Ingest runs as its own Job, `python -m copilot.ingest`, started by a person.
- Nothing starts it automatically: no deploy, sync hook, schedule or app
  start. A deploy calls no model.
- On the homelab the Job is created by hand from a suspended CronJob in the
  [homelab repo](https://github.com/maxim-grin/homelab). On Azure it is a
  Container Apps Job started by hand.

## Consequences

- Deploys do not depend on Ollama or LiteLLM.
- A deploy into an empty namespace has no chunks until someone starts the Job.
- A release with a new edition changes nothing stored until the Job runs. A
  parser, chunking or prefix change also needs `--force`, because unchanged
  files are skipped.
- Revisit if editions change often enough that the hand step is missed.
