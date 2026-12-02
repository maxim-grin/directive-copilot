# 0011: Accounts built in the app from pwdlib and PyJWT

Status: Accepted
Date: 2026-12-02

## Context

The demo needs named users with three disjoint roles (customer, reviewer,
admin) so that `/api/ask`, which bills a paid model, is not open to anyone
with the URL, and so the review queue has a real reviewer. The forces:

- `fastapi-users` is in maintenance mode, and the FastAPI docs now use
  `pwdlib` (Argon2) and `PyJWT` for the OAuth2 + JWT pattern. Read
  2026-12-02. We did not verify `fastapi-users`' internals; we judged it from
  its documentation: async-first, while this app is sync SQLAlchemy.
- Roles, admin-only account creation and the lockout policy would stay ours
  with either library, so the library saves only the login code.
- Measured on the development VM (QEMU virtual CPU, 4 vCPU, 3.8 GiB RAM,
  Ubuntu 6.8 kernel): `copilot.auth.hash_password("x" * 16)` took 0.067 s,
  0.061 s and 0.068 s on three runs with the default `PasswordHash.recommended()`
  Argon2 parameters. This is not the app pod's CPU limit; the pod timing is
  recorded in the accounts plan's Results.
- The homelab has a ~1.5 GB memory budget per app Deployment, so a second
  service (an identity provider) costs more than the login code it would save.

## Decision

Accounts live in the app. Passwords are hashed with `pwdlib[argon2]`; session
tokens are issued and read with `PyJWT` (HS256, `sub` = user id as a string,
8-hour expiry, key `AUTH_SECRET`, at least 32 characters). Admins create
accounts; there is no self-registration.

Not chosen:

- **An identity provider or Cloudflare Access / HTTP basic auth in front of
  the app.** Either adds a service or a shared credential per environment,
  and neither gives a per-user identity for roles or the reviewer name.
- **`fastapi-users`.** Maintenance mode, and its async-first design does not
  fit our sync SQLAlchemy. Roles, admin-only creation and lockout would still
  be ours.

## Consequences

- We own about a hundred lines of auth code and its tests, and keep the
  `pwdlib` and `PyJWT` APIs current ourselves.
- No lockout and no revocation are accepted risks. A stolen token is valid
  until it expires (8 hours) unless the user is disabled. Revisit if the app
  is used beyond demos.
- Rotating `AUTH_SECRET` signs everyone out. It is the only way to revoke all
  tokens at once.
- Role checks live in the API layer only; graph and judge code never import
  FastAPI.
