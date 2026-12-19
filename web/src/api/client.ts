import type { components } from "./schema";

export type Me = components["schemas"]["Me"];
export type Role = Me["role"];
export type UserOut = components["schemas"]["UserOut"];
export type Created = components["schemas"]["Created"];
export type Patch = components["schemas"]["Patch"];
export type AskResult =
  components["schemas"]["AskOut"] | components["schemas"]["HeldOut"];
export type Run = components["schemas"]["RunOut"];
export type RunSummary = components["schemas"]["RunSummary"];
export type Citation = components["schemas"]["CitationOut"];
export type ReviewPage = components["schemas"]["ReviewPageOut"];
export type ReviewSummary = components["schemas"]["ReviewSummaryOut"];
export type ReviewItem = components["schemas"]["ReviewItemOut"];
export type ReviewCitation = components["schemas"]["ReviewCitationOut"];
export type DecisionBody = components["schemas"]["DecisionIn"];
export type ReviewResult = components["schemas"]["ReviewResultOut"];
export type Liveness = components["schemas"]["Liveness"];
export type Cost = components["schemas"]["CostOut"];

/**
 * A non-2xx API response; callers branch on `status`. `runId` is set when the body
 * names a stored run (an ask's 502), `detail` only when the body's is a string.
 */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly runId?: number,
    readonly detail?: string,
  ) {
    super(message);
  }
}

async function errorFieldsOf(
  res: Response,
): Promise<{ runId?: number; detail?: string }> {
  try {
    const body: { run_id?: unknown; detail?: unknown } = await res.json();
    return {
      runId: typeof body.run_id === "number" ? body.run_id : undefined,
      // FastAPI's validation 422 puts a list here, which is not text to show.
      detail: typeof body.detail === "string" ? body.detail : undefined,
    };
  } catch {
    return {};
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
    const { runId, detail } = await errorFieldsOf(res);
    throw new ApiError(
      res.status,
      `${method} ${path} failed: ${res.status}`,
      runId,
      detail,
    );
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
export const ask = (question: string) =>
  request<AskResult>("POST", "/api/ask", { question });
export const listRuns = () => request<RunSummary[]>("GET", "/api/runs");
export const getRun = (id: number) => request<Run>("GET", `/api/runs/${id}`);
export const listUnseen = () =>
  request<RunSummary[]>("GET", "/api/runs?unseen=true");
export const markSeen = (id: number) =>
  request<void>("POST", `/api/runs/${id}/seen`, {});
export const listReviews = (cursor?: string) =>
  request<ReviewPage>(
    "GET",
    cursor === undefined
      ? "/api/reviews"
      : `/api/reviews?cursor=${encodeURIComponent(cursor)}`,
  );
export const getReview = (id: number) =>
  request<ReviewItem>("GET", `/api/reviews/${id}`);
export const decide = (id: number, body: DecisionBody) =>
  request<ReviewResult>("POST", `/api/reviews/${id}`, body);
export const fetchVersion = () => request<Liveness>("GET", "/healthz");
