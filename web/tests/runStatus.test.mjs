import assert from "node:assert/strict";
import { test } from "node:test";

import { showsFailed, showsUnverified } from "../src/runStatus.ts";

test("a customer gets the unverified card for rejected and expired runs only", () => {
  const shown = [
    "running",
    "answered",
    "failed",
    "pending_review",
    "approved",
    "edited",
    "rejected",
    "expired",
  ].filter((status) => showsUnverified(status, "customer"));
  assert.deepEqual(shown, ["rejected", "expired"]);
});

test("a reviewer and an admin never get the unverified card", () => {
  for (const role of ["reviewer", "admin"])
    for (const status of ["rejected", "expired"])
      assert.equal(showsUnverified(status, role), false);
});

test("only a customer's failed run gets the failed card", () => {
  const statuses = [
    "running",
    "answered",
    "failed",
    "pending_review",
    "rejected",
  ];
  assert.deepEqual(
    statuses.filter((status) => showsFailed(status, "customer")),
    ["failed"],
  );
  for (const role of ["reviewer", "admin"])
    assert.equal(showsFailed("failed", role), false);
});
