import type { Role, Run } from "./api/client";

/** What a customer sees for a run that got no verified answer; never the reviewer's reason. */
export const NOT_VERIFIED = "We couldn't verify an answer to this question.";

/** Plain words for a run's status; customers get a vague word for rejected and expired. */
export function statusWords(status: Run["status"], role: Role): string {
  const customer = role === "customer";
  switch (status) {
    case "running":
      return "Still running";
    case "answered":
      return "Answered";
    case "failed":
      return "Failed";
    case "pending_review":
      return "Waiting for review";
    case "approved":
      return "Approved";
    case "edited":
      return "Edited";
    case "rejected":
      return customer ? "Couldn't verify" : "Rejected";
    case "expired":
      return customer ? "Couldn't verify" : "Expired";
  }
}

/** Formats a cost for display; `null` means the price was unknown when the run was written. */
export function formatCost(usd: number | null): string {
  return usd === null ? "cost unknown" : `$${usd.toFixed(4)}`;
}

/** True when the asker gets the waiting card: a held run, or one still running for a customer. */
export function showsWaiting(status: Run["status"], role: Role): boolean {
  return (
    status === "pending_review" || (status === "running" && role === "customer")
  );
}

/** True when the asker gets the "couldn't verify" card: a customer's rejected or expired run. */
export function showsUnverified(status: Run["status"], role: Role): boolean {
  return role === "customer" && (status === "rejected" || status === "expired");
}

/** True when the asker gets the "something went wrong" card: a customer's failed run. */
export function showsFailed(status: Run["status"], role: Role): boolean {
  return role === "customer" && status === "failed";
}
