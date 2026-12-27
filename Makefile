# One place for every check command. Claude Code hooks, pre-commit and CI
# all call these targets, so a command changes here and nowhere else.
#
# Targets that need a tool the machine may not have (node, terraform)
# say so and exit non-zero rather than silently passing.

SHELL := bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

WEB := web
TF_DIRS := deploy/azure deploy/azure/bootstrap

.PHONY: help
help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

# --- Python -----------------------------------------------------------------

.PHONY: fmt
fmt: ## Format and auto-fix Python
	uv run ruff format .
	uv run ruff check --fix .

.PHONY: lint
lint: ## Lint + typecheck Python (no changes)
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy

# One variable, not an extra flag: -q and -v cancel each other out.
PYTEST_ARGS ?= -q

.PHONY: test
test: ## Unit tests: fake LLM + judge, no DB, no network (pytest's default markers)
	uv run pytest $(PYTEST_ARGS)

.PHONY: test-slow
test-slow: ## Tests that parse the real directive PDFs (about 90 s); no DB, no network
	uv run pytest -m test_slow $(PYTEST_ARGS)

.PHONY: test-integration
test-integration: ## Integration tests; needs DATABASE_URL pointing at Postgres + pgvector
	@# Exit 5 means no integration tests were collected yet; that's not a failure.
	uv run pytest -q -m integration || [ $$? -eq 5 ]

REPEAT ?= 3
# The homelab app's values, which the shell must not change. A missing trailing
# space in a prefix would lower search scores without any error.
EVAL_ENV := LLM_PROVIDER=openai_compatible CHAT_MODEL=chat JUDGE=llm \
  JUDGE_MODEL=judge CONFIDENCE_THRESHOLD=0.5 EMBED_MODEL=embed \
  EMBED_MODEL_NAME=nomic-embed-text:v1.5 EMBED_DIM=768 \
  EMBED_DOC_PREFIX='search_document: ' EMBED_QUERY_PREFIX='search_query: ' \
  PROFILE=homelab-openrouter

.PHONY: eval
eval: ## Score the question set with real models (costs money). REPEAT=3 AGAINST=file CASES=file
	$(EVAL_ENV) uv run python -m copilot.evals --repeat $(REPEAT)$(if $(AGAINST), --against '$(AGAINST)')$(if $(CASES), --cases '$(CASES)')

.PHONY: rewrite-probe
rewrite-probe: ## Search-only rewrite test; calls nothing unless RUN=1. FIRST=1 REPEAT=3 CASES=file REWRITES=file
	$(EVAL_ENV) uv run python -m copilot.evals.rewrite_probe --repeat $(REPEAT)$(if $(CASES), --cases '$(CASES)')$(if $(FIRST), --first)$(if $(REWRITES), --rewrites '$(REWRITES)')$(if $(RUN), --run)

.PHONY: eval-compare
eval-compare: ## Compare two saved eval runs, calling nothing. OLD=file NEW=file
	uv run python -m copilot.evals --compare '$(OLD)' '$(NEW)'

# --- Web ----------------------------------------------------------------------

.PHONY: lint-web
lint-web: require-node ## Prettier check, lint, typecheck, tests (fast; no build)
	cd $(WEB) && npx prettier --check . && npm run lint && npm run typecheck && npm test

.PHONY: check-web
check-web: lint-web ## lint-web + build + API types up to date
	cd $(WEB) && npm run build
	$(MAKE) api-types
	git diff --exit-code -- $(WEB)/openapi.json $(WEB)/src/api/schema.d.ts \
	  || { echo "API types are stale: run 'make api-types' and commit the result" >&2; exit 1; }

.PHONY: api-types
api-types: require-node ## Regenerate the TS client from FastAPI's OpenAPI schema
	uv run python -c "import json; from copilot.api import app; print(json.dumps(app.openapi()))" > $(WEB)/openapi.json
	$(WEB)/node_modules/.bin/openapi-typescript $(WEB)/openapi.json -o $(WEB)/src/api/schema.d.ts

# --- Image --------------------------------------------------------------------

.PHONY: check-image
check-image: ## Build the image and smoke test it against a throwaway database (Docker)
	tools/check_image.sh

.PHONY: restore-check
restore-check: ## Restore a dump onto a fresh server, with and without the role file (Docker, slow, not in make test)
	tools/restore_check.sh

# --- Infra --------------------------------------------------------------------

.PHONY: check-infra
check-infra: ## Terraform fmt + validate (no cloud access)
	@command -v terraform >/dev/null || { echo "terraform not installed" >&2; exit 1; }
	terraform fmt -check -recursive deploy/azure
	for dir in $(TF_DIRS); do \
	  terraform -chdir="$$dir" init -backend=false -input=false > /dev/null; \
	  terraform -chdir="$$dir" validate -no-color; \
	done

# --- Supply chain -------------------------------------------------------------

.PHONY: scan-models
scan-models: ## Fetch, hash-check and ModelAudit-scan the pinned weights; needs network
	uv run --group scan python -m tools.scan_models

.PHONY: audit
audit: require-node ## Audit locked Python and npm dependencies for known vulnerabilities
	uv run python tools/audit.py

# --- Helpers ------------------------------------------------------------------

.PHONY: require-node
require-node:
	@[ -x $(WEB)/node_modules/.bin/prettier ] || { echo "web deps missing: run 'npm --prefix $(WEB) ci'" >&2; exit 1; }
