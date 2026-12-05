import type { components } from "./schema";

export type Readiness = components["schemas"]["Readiness"];

/** Asks /readyz whether the database answers. Any failure, including a network error, is "unavailable". */
export async function fetchReadiness(): Promise<Readiness["status"]> {
  try {
    const res = await fetch("/readyz");
    if (!res.ok) return "unavailable";
    const body: Readiness = await res.json();
    return body.status;
  } catch {
    return "unavailable";
  }
}

export type Me = components["schemas"]["Me"];
export type Role = Me["role"];
export type UserOut = components["schemas"]["UserOut"];
export type Created = components["schemas"]["Created"];
export type Patch = components["schemas"]["Patch"];

/** A non-2xx API response; callers branch on `status`. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};

/** Registers the callback run on any 401 so a dead session clears the user everywhere. */
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    // A wrong password on /login is also a 401; the login form handles that itself.
    if (res.status === 401 && path !== "/api/auth/login") onUnauthorized();
    throw new ApiError(res.status, `${method} ${path} failed: ${res.status}`);
  }
  return res.status === 204 ? (undefined as T) : await res.json();
}

export const login = (username: string, password: string) =>
  request<Me>("POST", "/api/auth/login", { username, password });
export const logout = () => request<void>("POST", "/api/auth/logout", {});
export const fetchMe = () => request<Me>("GET", "/api/auth/me");
export const listUsers = () => request<UserOut[]>("GET", "/api/admin/users");
export const createUser = (username: string, role: Role) =>
  request<Created>("POST", "/api/admin/users", { username, role });
export const updateUser = (id: number, patch: Patch) =>
  request<UserOut>("PATCH", `/api/admin/users/${id}`, patch);
export const resetPassword = (id: number) =>
  request<Created>("POST", `/api/admin/users/${id}/reset-password`, {});
