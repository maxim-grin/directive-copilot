import type { Run } from "./api/client";

/** Plain words for a run's status, for pages that do not show its answer. */
export const STATUS_WORDS: Record<Run["status"], string> = {
  running: "Still running",
  answered: "Answered",
  failed: "Failed",
  pending_review: "Waiting for review",
  approved: "Approved",
  edited: "Edited",
  rejected: "Rejected",
  expired: "Couldn't verify",
};

/** Formats a cost for display; `null` means the price was unknown when the run was written. */
export function formatCost(usd: number | null): string {
  return usd === null ? "cost unknown" : `$${usd.toFixed(4)}`;
}
