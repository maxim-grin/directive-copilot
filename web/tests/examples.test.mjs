import assert from "node:assert/strict";
import { test } from "node:test";

import { EXAMPLES, exampleChips } from "../src/examples.ts";

test("chips leave out the question just asked even when the box is empty", () => {
  const chips = exampleChips("", `  ${EXAMPLES[0]} `);
  assert.equal(chips.length, 3);
  assert.ok(!chips.includes(EXAMPLES[0]));
});

test("chips leave out the box text too", () => {
  assert.ok(
    !exampleChips(EXAMPLES[1], EXAMPLES[0]).some(
      (c) => c === EXAMPLES[1] || c === EXAMPLES[0],
    ),
  );
});
