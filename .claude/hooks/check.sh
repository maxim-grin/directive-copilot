#!/usr/bin/env bash
# Stop: before Claude finishes a turn, run the fast checks on what changed.
# Exit 2 sends the failures back to Claude so it keeps working.
# Same targets as pre-commit and CI. Integration tests and evals are NOT
# run here (need Postgres / cost money): `make test-integration`, `make eval`.
set -uo pipefail

input=$(cat)
# Already continuing because of this hook: don't loop forever.
[[ "$(jq -r '.stop_hook_active // false' <<<"$input")" == "true" ]] && exit 0

cd "${CLAUDE_PROJECT_DIR:-$(pwd)}" || exit 0

problems=""

# Finished tasks stayed unticked: reviews update the ledger, and the plan is a
# separate file. Runs on a clean tree too, which is when it gets forgotten.
for ledger in .superpowers/sdd/*/progress.md; do
  [[ -f "$ledger" ]] || continue
  plan=$(sed -n '1s/^# SDD ledger — plan: //p' "$ledger")
  [[ -f "$plan" ]] || continue
  for n in $(sed -nE 's/^Task ([0-9]+): complete.*/\1/p' "$ledger" | sort -un); do
    open=$(awk -v heading="^### Task $n:" '
      /^### / { inside = ($0 ~ heading) }
      inside && /^- \[ \]/ { count++ }
      END { print count + 0 }' "$plan")
    [[ "$open" -eq 0 ]] || problems+=$'\n'"$plan: task $n is complete in the ledger but has $open unticked step(s). Tick, commit and push."
  done
done

changed=$( { git diff --name-only HEAD; git ls-files --others --exclude-standard; } 2>/dev/null | sort -u)

run(){ out=$("$@" 2>&1) || problems+=$'\n'"\$ $*"$'\n'"$(tail -n 40 <<<"$out")"; }

if grep -Eq '\.py$|^pyproject\.toml$|^uv\.lock$' <<<"$changed"; then
  run make lint
  run make test
fi

if grep -Eq '^web/' <<<"$changed"; then
  run make lint-web
fi

if grep -Eq '^copilot/migrations/versions/' <<<"$changed"; then
  # Only one migration head allowed.
  heads=$(uv run alembic heads 2>/dev/null | grep -c . || true)
  [[ "$heads" -gt 1 ]] && problems+=$'\n'"alembic has $heads heads; merge them."
fi

if [[ -n "$problems" ]]; then
  echo "Checks failed before finishing:$problems" >&2
  exit 2
fi
exit 0
