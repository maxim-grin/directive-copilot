import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  createUser,
  listUsers,
  resetPassword,
  updateUser,
  type Created,
  type Patch,
  type Role,
  type UserOut,
} from "../api/client";
import { usePageTitle } from "../usePageTitle";

const ROLES: Role[] = ["customer", "reviewer", "admin"];

export default function AdminUsersPage() {
  usePageTitle("Users");
  const [users, setUsers] = useState<UserOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Held in state only, and cleared on dismiss and when the page unmounts.
  const [secret, setSecret] = useState<Created | null>(null);
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("customer");
  // Blocks a second request while one runs, so a double-click cannot show a stale password.
  const [busy, setBusy] = useState(false);

  const reload = useCallback(
    () =>
      listUsers()
        .then(setUsers)
        .catch(() => setError("Could not refresh the list. Reload the page")),
    [],
  );

  useEffect(() => {
    void reload();
  }, [reload]);

  async function act(fn: () => Promise<void>, conflict: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await fn();
      await reload();
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(
        status === 409
          ? conflict
          : status === 422
            ? "Invalid username or role"
            : "Request failed",
      );
    } finally {
      setBusy(false);
    }
  }

  const patch = (id: number, p: Patch) =>
    act(
      async () => void (await updateUser(id, p)),
      "You cannot demote or disable yourself",
    );

  function create(e: FormEvent) {
    e.preventDefault();
    void act(async () => {
      setSecret(await createUser(username, role));
      setUsername("");
    }, "That username is taken");
  }

  return (
    <main id="content">
      <h1>Users</h1>
      {error && <p role="alert">{error}</p>}
      {secret && (
        <div role="alert">
          <p>
            Temporary password for {secret.user.username}:{" "}
            <code>{secret.temporary_password}</code>
          </p>
          <p>Shown once. Copy it now.</p>
          <button
            className="btn btn-quiet"
            type="button"
            onClick={() => setSecret(null)}
          >
            Dismiss
          </button>
        </div>
      )}
      <form className="stack" onSubmit={create}>
        <label htmlFor="new-username">Username</label>{" "}
        <input
          id="new-username"
          name="username"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
        />{" "}
        <label htmlFor="new-role">Role</label>{" "}
        <select
          id="new-role"
          name="role"
          value={role}
          onChange={(e) => setRole(e.target.value as Role)}
        >
          {ROLES.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>{" "}
        <button className="btn" type="submit" disabled={busy}>
          Create user
        </button>
      </form>
      {users === null && !error && <p role="status">Loading…</p>}
      {users !== null && (
        <div
          className="table-wrapper"
          tabIndex={0}
          role="region"
          aria-labelledby="users-caption"
        >
          <table role="table">
            <caption id="users-caption" className="visually-hidden">
              Users
            </caption>
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col" role="columnheader">
                  Username
                </th>
                <th scope="col" role="columnheader">
                  Role
                </th>
                <th scope="col" role="columnheader">
                  Status
                </th>
                <th scope="col" role="columnheader">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {users.map((u) => (
                <tr key={u.id} role="row">
                  <td role="cell" className="cell-first">
                    {u.username}
                  </td>
                  <td role="cell" data-label="Role">
                    <select
                      aria-label={`Role for ${u.username}`}
                      value={u.role}
                      disabled={busy}
                      onChange={(e) =>
                        void patch(u.id, { role: e.target.value as Role })
                      }
                    >
                      {ROLES.map((r) => (
                        <option key={r}>{r}</option>
                      ))}
                    </select>
                  </td>
                  <td role="cell" data-label="Status">
                    {u.disabled ? "Disabled" : "Active"}
                  </td>
                  <td role="cell" data-label="Actions">
                    <button
                      className="btn btn-quiet"
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void patch(u.id, { disabled: !u.disabled })
                      }
                    >
                      {u.disabled ? "Enable" : "Disable"}
                    </button>{" "}
                    <button
                      className="btn btn-quiet"
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void act(
                          async () => setSecret(await resetPassword(u.id)),
                          "Request failed",
                        )
                      }
                    >
                      Reset password
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
