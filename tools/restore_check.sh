#!/usr/bin/env bash
# Prove the runbook's restore: pg_restore --exit-on-error onto a fresh server
# fails without copilot/metrics_role.sql and works after it.
# Starts two throwaway servers and removes everything it created.
set -euo pipefail
cd "$(dirname "$0")/.."

image='pgvector/pgvector:0.8.7-pg16@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f'
a=feat-metrics-views-restore-a
b=feat-metrics-views-restore-b
# Overridable only so the check can be shown to fail on a broken role file.
role_file=${ROLE_FILE:-copilot/metrics_role.sql}
start=$SECONDS
work=$(mktemp -d)

# Only containers this run started, so a pre-existing one is never removed.
started=()
cleanup() {
  rm -rf "$work"
  if [ "${#started[@]}" -gt 0 ]; then
    docker rm -f -v "${started[@]}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

fail() { echo "FAIL: $1" >&2; exit 1; }
pass() { echo "PASS: $1"; }

wait_for() {
  for _ in $(seq 30); do
    "$@" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

start_server() {
  if docker inspect "$1" >/dev/null 2>&1; then
    fail "container $1 already exists; remove it yourself, this script will not"
  fi
  docker run -d --name "$1" "${@:2}" -e POSTGRES_USER=copilot \
    -e POSTGRES_PASSWORD=copilot -e POSTGRES_DB=copilot "$image" >/dev/null
  started+=("$1")
  # Over TCP: the socket also answers during first-start setup, before a restart.
  wait_for docker exec "$1" pg_isready -h 127.0.0.1 -U copilot \
    || fail "$1 did not start"
}
# psql as the superuser on server B.
psql_b() { docker exec -i "$b" psql -U copilot -v ON_ERROR_STOP=1 "$@"; }

# A: the migrated database. A random loopback port, so nothing can clash.
start_server "$a" -p 127.0.0.1::5432
port=$(docker port "$a" 5432/tcp | head -n 1 | sed 's/.*://')
DATABASE_URL="postgresql+psycopg://copilot:copilot@127.0.0.1:$port/copilot" \
  uv run python -m copilot.migrate || fail "migrating server A"
docker exec "$a" pg_dump -U copilot -Fc -f /tmp/copilot.dump copilot
docker cp "$a:/tmp/copilot.dump" "$work/copilot.dump"
docker rm -f -v "$a" >/dev/null # a dump holds no role settings, so A is not needed

start_server "$b"
docker cp "$work/copilot.dump" "$b:/tmp/copilot.dump"
restore() {
  docker exec "$b" pg_restore --exit-on-error -U copilot -d "$1" /tmp/copilot.dump
}

# Case 1: no role file, so the restore must stop on the missing role.
psql_b -d postgres -c 'CREATE DATABASE without_role' >/dev/null
if err=$(restore without_role 2>&1); then
  fail "restore without the role file succeeded"
fi
[[ "$err" == *'role "metrics_reader" does not exist'* ]] \
  || fail "restore failed for another reason: $err"
pass "restore without the role file fails: role \"metrics_reader\" does not exist"

# Case 2: the role file piped in, exactly as the README runbook does it.
psql_b -d postgres -f - <"$role_file" >/dev/null || fail "role file did not run"
psql_b -d postgres -f - <"$role_file" >/dev/null || fail "role file is not idempotent"
pass "role file runs twice without error"
psql_b -d postgres -c 'CREATE DATABASE with_role' >/dev/null
restore with_role || fail "restore with the role file failed"
for view in runs usage passages; do
  rows=$(psql_b -d with_role -tA <<SQL
SET ROLE metrics_reader;
SELECT count(*) FROM metrics.$view;
SQL
  ) || fail "metrics_reader cannot read metrics.$view"
  [[ "$(tail -n 1 <<<"$rows")" =~ ^[0-9]+$ ]] || fail "metrics.$view returned '$rows'"
done
pass "restore with the role file works, metrics_reader reads metrics.runs, metrics.usage and metrics.passages"
config=$(psql_b -d postgres -tAc \
  "SELECT array_to_string(rolconfig, ',') FROM pg_roles WHERE rolname = 'metrics_reader'")
[ "$config" = "default_transaction_read_only=on,statement_timeout=10s" ] \
  || fail "metrics_reader settings are '$config'"
pass "the role file set default_transaction_read_only=on and statement_timeout=10s on metrics_reader"

echo "restore check took $((SECONDS - start)) s"
