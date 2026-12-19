#!/usr/bin/env bash
# Build the app image and prove it migrates, ingests, searches, serves and
# notices a lost database.
# Starts its own throwaway database and removes everything it created.
set -euo pipefail
cd "$(dirname "$0")/.."

# Unique per run, so cleanup can never remove someone else's container.
name="dc-check-$$-$RANDOM"
image="$name:local"
db="$name-db"
app="$name-app"
url="postgresql+psycopg://copilot:copilot@$db:5432/copilot"
# As the cluster runs it: the image must not need to write outside /tmp.
locked=(--network "$name" --user 10001:10001 --read-only --tmpfs /tmp
  --cap-drop ALL --security-opt no-new-privileges -e "DATABASE_URL=$url"
  -e "AUTH_SECRET=image-check-secret-0123456789abcdef")

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    for container in "$app" "$db"; do
      if docker inspect "$container" >/dev/null 2>&1; then
        docker logs --tail 40 "$container" >&2 || true
      fi
    done
  fi
  rm -f "${jar:-}"
  docker rm -f -v "$app" "$db" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
  docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fail() { echo "FAIL: $1" >&2; exit 1; }
ok() { echo "ok: $1"; }

# Retry a command for up to 30 s.
wait_for() {
  for _ in $(seq 30); do
    "$@" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

# The HTTP status of a path, "000" if nothing answers.
status_of() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$base$1" || true
}

# The body, not the status: an unknown path gets the page with a 200.
healthy() {
  [[ "$(curl -fs --max-time 5 "$base/healthz")" == *'"status":"ok"'* ]]
}

docker build -t "$image" .
ok "built, $(docker image inspect --format '{{.Size}}' "$image") bytes"

user=$(docker image inspect --format '{{.Config.User}}' "$image")
[ "$user" = "10001:10001" ] || fail "image user is '$user'"
docker run --rm --network none "$image" sh -c \
  '! test -e web/node_modules && ! python -c "import pytest" 2>/dev/null' \
  || fail "image holds web/node_modules or dev dependencies"
ok "runs as $user, no node_modules or dev dependencies"

docker network create "$name" >/dev/null
docker run -d --name "$db" --network "$name" -e POSTGRES_USER=copilot \
  -e POSTGRES_PASSWORD=copilot -e POSTGRES_DB=copilot \
  pgvector/pgvector:pg16 >/dev/null
# Over TCP: the socket also answers during first-start setup, before a restart.
wait_for docker exec "$db" pg_isready -h 127.0.0.1 -U copilot \
  || fail "database did not start"

for run in first second; do
  docker run --rm "${locked[@]}" "$image" python -m copilot.migrate \
    || fail "$run migration"
  ok "$run migration"
done
extension=$(docker exec "$db" psql -U copilot -d copilot -tAc \
  "SELECT extname FROM pg_extension WHERE extname = 'vector'")
[ "$extension" = "vector" ] || fail "vector extension is missing"
ok "vector extension exists"

# The fake provider and judge: the real ones would need a model gateway.
fake=("${locked[@]}" -e LLM_PROVIDER=fake -e JUDGE=fake -e EMBED_MODEL_NAME=fake)
for run in first second; do
  log=$(docker run --rm "${fake[@]}" "$image" python -m copilot.ingest 2>&1) \
    || { echo "$log" >&2; fail "$run ingest"; }
  ok "$run ingest"
done
[ "$(grep -c ' unchanged: ' <<<"$log")" = 2 ] \
  || { echo "$log" >&2; fail "second ingest did not leave both unchanged"; }
ok "second ingest unchanged"
found=$(docker run --rm "${fake[@]}" "$image" \
  python -m copilot.search "Who must be notified before flaring?") \
  || fail "search"
[[ "$found" == "1. distance "* ]] || fail "search printed no result"
ok "search prints a result"

# Asking calls the fake chat model, so the image needs no gateway either.
docker run -d --name "$app" "${fake[@]}" -p 127.0.0.1::8000 "$image" >/dev/null
base="http://$(docker port "$app" 8000/tcp)"
wait_for healthy || fail "/healthz did not answer ok"
ok "/healthz ok"
# pyproject.toml is the only source of the version, so the image must hold it.
want=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -n 1)
[ -n "$want" ] || fail "pyproject.toml has no version"
[[ "$(curl -fs --max-time 5 "$base/healthz")" == *"\"version\":\"$want\""* ]] \
  || fail "/healthz does not report version $want"
ok "/healthz reports version $want"
code=$(status_of /readyz)
[ "$code" = 200 ] || fail "/readyz is $code with the database up"
ok "/readyz 200"
page=$(curl -fsS --max-time 10 "$base/") || fail "/ is not served"
[[ "$page" == *"Directive Copilot"* ]] || fail "/ is not the page"
ok "/ serves the page"
script=$(grep -o '/assets/[^"]*\.js' <<<"$page") || fail "the page names no script"
# The page in a script's place also answers 200, so the type is what tells.
served=$(curl -fsS -o /dev/null -w '%{content_type}' --max-time 10 \
  "$base$script") || fail "$script is not served"
[[ "$served" == *javascript* ]] || fail "$script is served as '$served'"
ok "$script is javascript"

# Asking reads config/prices.yaml and the runs table from migration 0004, so a
# missing file or migration shows up here as a failed ask.
admin_user=check-admin
admin_pass=image-check-admin-0123
customer=check-customer
docker run --rm "${fake[@]}" -e ADMIN_USERNAME="$admin_user" \
  -e ADMIN_PASSWORD="$admin_pass" "$image" python -m copilot.users create-admin \
  || fail "create-admin"
jar=$(mktemp)
api() { curl -fsS --max-time 20 -b "$jar" -c "$jar" -H 'Content-Type: application/json' "$@"; }
api -X POST "$base/api/auth/login" \
  --data "{\"username\":\"$admin_user\",\"password\":\"$admin_pass\"}" >/dev/null \
  || fail "admin login"
created=$(api -X POST "$base/api/admin/users" \
  --data "{\"username\":\"$customer\",\"role\":\"customer\"}") \
  || fail "admin could not create a customer"
temp=$(grep -o '"temporary_password":"[^"]*"' <<<"$created" | cut -d'"' -f4)
[ -n "$temp" ] || fail "no temporary password in the create response"
api -X POST "$base/api/auth/login" \
  --data "{\"username\":\"$customer\",\"password\":\"$temp\"}" >/dev/null \
  || fail "customer login"
asked=$(api -X POST "$base/api/ask" \
  --data '{"question":"Who must be notified before flaring?"}') \
  || fail "ask did not return 200"
[[ "$asked" == *'"status":"answered"'* ]] || fail "ask did not answer: $asked"
run_id=$(grep -o '"run_id":[0-9]*' <<<"$asked" | cut -d: -f2)
ok "customer asks and gets an answer"
listed=$(api "$base/api/runs") || fail "/api/runs"
[[ "$listed" == *"\"id\":$run_id,"* ]] || fail "/api/runs does not list run $run_id"
ok "/api/runs lists the run"
# Only the bundled language model can refuse this, so a 422 proves it is in the
# image and loads on a read-only root.
refused=$(curl -sS --max-time 20 -b "$jar" -H 'Content-Type: application/json' \
  -X POST "$base/api/ask" -w '\n%{http_code}' \
  --data '{"question":"¿Cuál es la incertidumbre máxima del volumen mensual para los sistemas de gas?"}') \
  || fail "non-English ask did not get a response"
refused_code=$(tail -n 1 <<<"$refused")
refused_body=$(sed '$d' <<<"$refused")
[ "$refused_code" = 422 ] && [[ "$refused_body" == *"couldn't understand your question"* ]] \
  || fail "non-English ask is $refused_code: $refused_body"
ok "non-English question is refused with 422"
rm -f "$jar"

docker stop "$db" >/dev/null
code=$(status_of /readyz)
[ "$code" = 503 ] || fail "/readyz is $code with the database stopped"
ok "/readyz 503 with the database stopped"
healthy || fail "/healthz is not ok with the database stopped"
ok "/healthz still ok"
