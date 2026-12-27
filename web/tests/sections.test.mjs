import assert from "node:assert/strict";
import { test } from "node:test";

import { canSeeSections } from "../src/sections.ts";

test("only an admin can see the sections search found", () => {
  assert.equal(canSeeSections("admin"), true);
  assert.equal(canSeeSections("customer"), false);
  assert.equal(canSeeSections("reviewer"), false);
});
