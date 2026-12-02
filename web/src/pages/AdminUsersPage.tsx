import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  createUser,
  listUsers,
  resetPassword,
  updateUser,
  type Created,
  type Patch,
  type Role,
  type UserOut,
} from "../api/client";

const ROLES: Role[] = ["customer", "reviewer", "admin"];

export default function AdminUsersPage() {
  const [users, setUsers] = useState<UserOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  // Held in state only, and cleared on dismiss and when the page unmounts.
  const [secret, setSecret] = useState<Created | null>(null);
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("customer");

  const reload = useCallback(
    () =>
      listUsers()
        .then(setUsers)
        .catch(() => setError("Could not load users")),
    [],
  );

  useEffect(() => {
    void reload();
  }, [reload]);

  async function act(fn: () => Promise<void>) {
    setError(null);
    try {
      await fn();
      await reload();
    } catch {
      setError("Request failed (you cannot demote or disable yourself)");
    }
  }

  const patch = (id: number, p: Patch) =>
    act(async () => void (await updateUser(id, p)));

  function create(e: FormEvent) {
    e.preventDefault();
    void act(async () => {
      setSecret(await createUser(username, role));
      setUsername("");
    });
  }

  return (
    <main>
      <h1>Users</h1>
      {error && <p role="alert">{error}</p>}
      {secret && (
        <div role="alert">
          <p>
            Temporary password for {secret.user.username}:{" "}
            <code>{secret.temporary_password}</code>
          </p>
          <p>Shown once. Copy it now.</p>
          <button type="button" onClick={() => setSecret(null)}>
            Dismiss
          </button>
        </div>
      )}
      <form onSubmit={create}>
        <label>
          Username{" "}
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
          />
        </label>{" "}
        <label>
          Role{" "}
          <select
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
          >
            {ROLES.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </label>{" "}
        <button type="submit">Create user</button>
      </form>
      <table>
        <thead>
          <tr>
            <th>Username</th>
            <th>Role</th>
            <th>Status</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.id}>
              <td>{u.username}</td>
              <td>
                <select
                  aria-label={`Role for ${u.username}`}
                  value={u.role}
                  onChange={(e) =>
                    void patch(u.id, { role: e.target.value as Role })
                  }
                >
                  {ROLES.map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
              </td>
              <td>{u.disabled ? "Disabled" : "Active"}</td>
              <td>
                <button
                  type="button"
                  onClick={() => void patch(u.id, { disabled: !u.disabled })}
                >
                  {u.disabled ? "Enable" : "Disable"}
                </button>{" "}
                <button
                  type="button"
                  onClick={() =>
                    void act(async () => setSecret(await resetPassword(u.id)))
                  }
                >
                  Reset password
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
