# Accounts and roles: design

Users, login and three roles, so the demo is shown to people you pick, the
review queue (stage 4) has a real reviewer, and `/api/ask`, which spends money
on `chat`, isn't open to anyone with the URL. Follows the pattern in the
FastAPI docs' OAuth2 + JWT tutorial, with a few changes below.

## Intent

You hand out accounts to people you choose. Customers ask questions,
reviewers review answers, and you (admin) create accounts and see all runs.
Roles are separate duties, not a ladder: no role does another's job.
The same image runs on the homelab and Azure; only env vars differ. Reverses
PLAN's out-of-scope line "Auth / users" and its hard-coded `reviewer = "demo"`.

## Evidence

- Cost per answer on `chat` isn't measured yet (graph milestone records it).
  Until then the exposure is "every ask bills a paid model".
- Not measured: Argon2 hash time on the app pod's CPU limit, and so login
  latency. The first plan task measures it and records it.
- Not checked: whether the homelab Ingress is reachable beyond the LAN. Azure's
  is public by design (PLAN's done criteria want a public URL).
- Library state, read 2026-12-02: `fastapi-users` is in maintenance mode, and
  the FastAPI docs now use `pwdlib` (Argon2) and `PyJWT`.

## Goals

- Three disjoint roles. **customer**: ask, and see their own question
  history. **reviewer**: the review queue and resuming reviews, nothing else.
  **admin**: manage users and see all questions and runs (read-only); an admin
  can't ask or review. A person who needs two duties gets two accounts, for
  example an admin who wants to try the demo creates themselves a customer.
- A login page, a session that survives page loads, and logout.
- Admin page: list users; create a user (username and role) and show the
  generated temporary password once; disable and re-enable; change role; reset
  a password (new temporary password shown once).
- A disabled user or a changed role takes effect on the next request.
- Probes (`/healthz`, `/readyz`) stay open.

## Non-goals

Self-registration, email, a user changing their own password, login lockout
or rate limiting (accepted risk, below), token refresh or revocation, MFA,
SSO, per-user quotas. "My questions" and the admin run list arrive with the
graph change, because `runs` doesn't exist yet; this change only provides the
roles and the dependencies they use.

## Anti-goals

- A password, token or hash in a log, error body or URL.
- An API route reachable without a login by mistake. Routes are denied by
  default; a route opts out only for probes and login.
- Unknown and known usernames distinguishable by response or timing.

## Constraints

- Libraries: `pwdlib[argon2]` and `PyJWT`, nothing else new.
- Sync SQLAlchemy like the rest of the app; no async engine.
- No Azure SDK; secrets come in as env vars.
- Graph and judge code never imports FastAPI, so role checks live in the API
  layer only.
- Accepted risk: no lockout. Mitigations are generated passwords of at least
  16 characters, Argon2's cost, and the hourly ask cap in the graph change.
  Revisit if the app is used beyond demos.
- A stolen token stays valid until it expires (8 hours) unless the user is
  disabled, because there is no revocation. Disabling is the kill switch.

## Approaches

- **`fastapi-users`:** less login code, but in maintenance mode, probably
  async-first (unchecked; this app is sync), and roles, admin-only creation
  and lockout would still be ours. Not chosen.
- **External identity provider** (a small self-hosted one) with an OIDC
  client in the app: least auth code, but another Deployment per environment
  against a ~1.5 GB memory budget, and a redirect flow. Not chosen.
- **The FastAPI docs' pattern, hand-built (chosen):** `pwdlib` + `PyJWT` +
  a `users` table. About a hundred lines plus the admin endpoints and page.
- Dropped earlier: a shared password list behind HTTP Basic. It had no
  identity, so it couldn't give roles or a reviewer name.

## Design

**Data.** Next migration adds
`users (id, username unique lower-cased, password_hash, role, disabled_at
null, created_at)` with `role` constrained to `customer | reviewer | admin`.
Usernames are stored lower-case and compared lower-case.

**Login.** `POST /api/auth/login` takes a JSON body `{username, password}`
(not the docs' `OAuth2PasswordRequestForm`: `/docs` Authorize can't set our
cookie, so a form login would buy nothing and would need `python-multipart`). It verifies with `pwdlib`, running a dummy
verification when the username is unknown so timing doesn't show which names
exist. Every failure returns the same 401. On success it signs a JWT
(`sub` = user id, HS256, 8-hour expiry, key `AUTH_SECRET`) and sets it as an
HttpOnly, `SameSite=Lax` cookie, `Secure` unless `ENV=local`. `POST
/api/auth/logout` clears it; `GET /api/auth/me` returns `{username, role}`.

**Per request.** One dependency reads the cookie, decodes the token, loads the
user, and rejects a missing, disabled or deleted user. Role and disabled state
come from the database each time, never from the token. `require_role(*roles)`
builds on it and allows a user whose role is in the list. CSRF: `SameSite=Lax`
keeps the cookie off cross-site POSTs, and every state-changing route accepts
only JSON bodies.

**Deny by default.** The API router carries the login dependency; only
`/healthz`, `/readyz` and `/api/auth/login` sit outside it. The built SPA
shell is served ungated so the login page can load; every `/api` call
inside it is gated. A test walks the OpenAPI route list and fails if any
other route lacks the dependency.

**Admin endpoints** (role admin): `GET /api/admin/users`, `POST
/api/admin/users {username, role}` returning the temporary password once,
`PATCH /api/admin/users/{id} {role?, disabled?}`, `POST
/api/admin/users/{id}/reset-password` returning a new one once. Temporary
passwords come from `secrets.token_urlsafe(12)` (16 characters). An admin
can't disable or demote themselves, so the last admin can't be removed.

**First admin.** `python -m copilot.users create-admin` reads
`ADMIN_USERNAME` and `ADMIN_PASSWORD` (at least 12 characters) and creates an
admin only if none exists. It is a command started by hand after migrate, as
ingest is, not an app startup step: the app must serve liveness without a
database. `AUTH_SECRET` must be at least 32 characters or the app refuses to
start.

**Web.** A login page, the current user and a logout button in the layout, and
an admin users page. Routes redirect to login on a 401.

**Docs.** ADR 0011 (accounts built in the app from `pwdlib` and `PyJWT`, not
an identity provider or `fastapi-users`). PLAN: the out-of-scope line,
the data model (`users`), and the API table (auth and admin routes). README:
creating the first admin and rotating `AUTH_SECRET` (it signs everyone out).
The homelab Secret and Azure secret changes live in their own repos.

## Tests

No cookie, a bad token, an expired token, a disabled user and a deleted user
are each 401; the same message for a wrong password and an unknown username;
a role change and a disable apply on the next request; each role passes
its own routes and gets 403 on every other role's (an admin can't ask, a
reviewer can't ask or open admin routes, a customer can't review); the deny-by-default walk; admin
can't disable or demote themselves; temporary passwords appear only in the
create and reset responses; `create-admin` is idempotent; `AUTH_SECRET` under
32 characters refuses startup; no log line or response body contains a
password or token.

## Done means

`make test` green. On the cluster after `create-admin`: login works in a
browser, a customer gets 403 on the admin routes, and probes still pass.
Plan Results records Argon2 hash time and login latency on the pod.

## Left to the builder

Module layout (`auth.py`, `users.py`, routes), Argon2 parameters if the
default is too slow on the pod, token claims beyond `sub` and `exp`, and the
admin page's look.
