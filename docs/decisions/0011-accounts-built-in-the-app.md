# 0011: Accounts built in the app from pwdlib and PyJWT

Status: Accepted
Date: 2026-12-02

## Context

The app needs an account for each user, so that `/api/ask`, which bills a paid
model, is not open to anyone with the URL. Review also has to be done by a real
reviewer, which calls for three completely separate roles (customer, reviewer,
admin). The forces:

- `fastapi-users` is in maintenance mode. The FastAPI docs use `pwdlib`
  (Argon2) and `PyJWT` for this pattern.
- Roles and admin-only account creation are ours to build with or without
  `fastapi-users`, so it saves only the login code.
- Measured on the development VM (QEMU virtual CPU, 4 vCPU, 3.8 GiB RAM,
  Ubuntu 6.8 kernel): `copilot.auth.hash_password("x" * 16)` took 0.067 s,
  0.061 s and 0.068 s on three runs with the default `PasswordHash.recommended()`
  Argon2 parameters. This is not the app pod's CPU limit; the pod timing is
  recorded in the accounts plan's Results.
- An identity provider means another Deployment in every environment, which
  costs more memory and upkeep than the login code it would save.

## Decision

Accounts live in the app. Passwords are hashed with `pwdlib[argon2]`; session
tokens are issued and read with `PyJWT` (HS256, `sub` = user id as a string,
8-hour expiry, key `AUTH_SECRET`, at least 32 characters). Admins create
accounts; there is no self-registration.

Not chosen:

- **An identity provider or Cloudflare Access / HTTP basic auth in front of
  the app.** Either adds a service or a shared credential per environment,
  and neither gives a per-user identity for roles or the reviewer name.
- **`fastapi-users`.** In maintenance mode, and roles and admin-only creation
  would still be ours to build.

## Consequences

- We own a few hundred lines of auth code and its tests, and keep the
  `pwdlib` and `PyJWT` APIs current ourselves.
- No lockout and no revocation are accepted risks. A stolen token is valid
  until it expires (8 hours) unless the user is disabled. Revisit if the app
  is used beyond demos.
- Rotating `AUTH_SECRET` signs everyone out. It is the only way to revoke all
  tokens at once.
- Role checks live in the API layer only; graph and judge code never import
  FastAPI.
