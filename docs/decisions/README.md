# Architecture decision records

One file per decision that shapes the system and would be expensive or
confusing to reverse. A PR that makes or reverses such a decision adds or
supersedes a record in the same PR.

## Writing one

1. Copy `template.md` to `NNNN-short-title.md`, using the next free number.
2. Fill in Context (the forces, with measured numbers where they exist),
   Decision (what we do, stated as a rule), and Consequences (what it costs,
   what it rules out).
3. Add a row to the index below.

## Superseding one

Records are history, so they are never rewritten:

- Write a new record that states the new decision and links the old one.
- In the old record, change **only** the `Status:` line, to
  `Superseded by [NNNN](NNNN-....md)`. Never edit its Context or Decision.

`.claude/hooks/protect-files.sh` enforces this for agents: a committed
record accepts an edit to its Status line and nothing else.

## Index

| # | Decision | Status |
| --- | --- | --- |
| [0001](0001-homelab-first-config-only-move-to-azure.md) | Homelab first; the move to Azure is config-only | Accepted |
| [0002](0002-confidence-comes-from-a-pluggable-judge.md) | Confidence comes from a pluggable judge, never the answering model | Accepted; its quote check is amended by [0026](0026-quotes-may-differ-in-whitespace.md) |
| [0003](0003-kustomize-on-the-homelab-terraform-on-azure.md) | Kustomize on the homelab, Terraform on Azure | Superseded by 0006 |
| [0004](0004-tools-enforce-rules-the-makefile-owns-commands.md) | Tools enforce rules; the Makefile owns the commands | Accepted |
| [0005](0005-hosted-llms-same-models-in-both-environments.md) | Hosted LLMs, the same models in both environments | Superseded by 0008 |
| [0006](0006-argocd-manifests-in-homelab-terraform-on-azure.md) | ArgoCD manifests in the homelab repo, Terraform on Azure | Superseded by 0007 |
| [0007](0007-dev-cluster-destroyed-manifests-unchanged.md) | ArgoCD manifests in homelab, Terraform on Azure, no dev cluster | Accepted |
| [0008](0008-zero-data-retention-off-for-now.md) | Hosted LLMs through direct providers, no zero data retention yet | Accepted |
| [0009](0009-migrations-run-as-a-separate-command.md) | Migrations run as a separate command, never at app start | Accepted |
| [0010](0010-ingest-is-started-by-hand.md) | Ingest is a Job started by hand; no deploy calls a model | Accepted |
| [0011](0011-accounts-built-in-the-app.md) | Accounts built in the app from pwdlib and PyJWT, not an identity provider or fastapi-users | Accepted |
| [0012](0012-english-only-questions-and-answers.md) | English only, enforced by a bundled fastText detector before any model call | Accepted |
| [0013](0013-human-review-uses-a-langgraph-checkpointer.md) | Human review resumes from a LangGraph Postgres checkpointer | Accepted |
| [0014](0014-unreviewed-runs-expire.md) | Held runs nobody reviews expire after a TTL, swept by the cleaner loop | Accepted |
| [0015](0015-supply-chain-controls-are-small-and-verified.md) | Supply-chain controls are small and verified in CI | Accepted; the "no model scanner" decision is amended by [0019](0019-model-weights-are-scanned-in-ci.md) |
| [0016](0016-released-answers-carry-a-linked-valid-citation.md) | A released answer carries a valid citation identified by directive, section and edition, linked to the AER PDF | Accepted |
| [0017](0017-reviewers-edit-by-dropping-citations-only.md) | Reviewers edit by dropping citations, never adding them | Accepted |
| [0018](0018-the-live-judge-returns-a-verdict-not-a-probability.md) | The live judge returns a verdict, not a probability; the supported-question wording is measured | Accepted |
| [0019](0019-model-weights-are-scanned-in-ci.md) | Model weights are scanned in CI | Accepted |
| [0020](0020-normalize-directive-text-at-ingest.md) | Directive text is normalized at ingest; the exact citation check stays | Accepted; its chunk rules are amended by [0024](0024-tables-stay-whole-in-chunks.md) and its exact check by [0026](0026-quotes-may-differ-in-whitespace.md) |
| [0021](0021-evals-run-from-a-working-tree.md) | Evals run from a working tree against the cluster's data and write nothing to its database; what counts as a better result is in [0023](0023-when-an-eval-result-justifies-a-change.md); a chunking change can be measured before it is deployed, see [0024](0024-tables-stay-whole-in-chunks.md) | Accepted |
| [0022](0022-keyword-search-ranks-by-bm25.md) | Keyword search ranks by BM25, computed in the query | Accepted |
| [0023](0023-when-an-eval-result-justifies-a-change.md) | When an eval result justifies a change | Accepted; its numbers are replaced by [0025](0025-eval-limits-after-bm25.md) |
| [0024](0024-tables-stay-whole-in-chunks.md) | Tables stay whole in chunks, or repeat their caption and headings | Accepted |
| [0025](0025-eval-limits-after-bm25.md) | Eval limits after BM25 | Accepted; its limits are replaced by [0028](0028-eval-limits-after-the-judge-fix.md) |
| [0026](0026-quotes-may-differ-in-whitespace.md) | Quotes may differ from the directive in whitespace, and in nothing else | Accepted; its rule 2 is amended by [0037](0037-quote-check-ignores-exponent-form-first-letter-case-and-one-ending-mark.md) |
| [0027](0027-hold-when-the-judge-gives-no-verdict.md) | Hold an answer when the judge gives no verdict | Accepted |
| [0028](0028-eval-limits-after-the-judge-fix.md) | Eval limits after the judge fix | Accepted |
| [0029](0029-answers-say-what-was-not-found.md) | Answers say what was not found, not what the directives lack | Accepted |
| [0030](0030-the-live-judge-keeps-its-question.md) | The live judge keeps its question | Accepted |
| [0031](0031-read-a-verdict-in-markdown-or-on-the-last-line.md) | Read a verdict in Markdown, or alone on the last line | Accepted |
| [0032](0032-eval-limits-after-the-parser-fix.md) | Eval limits after the parser fix | Superseded by 0034 |
| [0033](0033-ten-passages-go-to-the-model.md) | Ten passages go to the model | Accepted |
| [0034](0034-eval-limits-after-ten-passages.md) | Eval limits after ten passages | Superseded by 0036 |
| [0035](0035-plain-answers-first.md) | Plain answers first | Accepted |
| [0036](0036-eval-limits-after-plain-answers.md) | Eval limits after plain answers | Accepted |
| [0037](0037-quote-check-ignores-exponent-form-first-letter-case-and-one-ending-mark.md) | The quote check also ignores the exponent form, the first letter's case and one ending mark | Accepted |
| [0038](0038-usage-metrics-through-views.md) | Usage metrics through views | Accepted |
