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
