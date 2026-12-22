import assert from "node:assert/strict";
import { test } from "node:test";

import { showWorried } from "../src/worried.ts";

const q = (quote) => [{ quote }];

test("the number with dashes shows the bar", () => {
  assert.equal(showWorried(q("Call 1-800-222-6514 within 24 hours.")), true);
});

test("the number with spaces shows the bar", () => {
  assert.equal(showWorried(q("Call 1 800 222 6514.")), true);
});

test("the number with non-breaking hyphens shows the bar", () => {
  assert.equal(showWorried(q("Call 1\u2011800\u2011222\u20116514.")), true);
});

test("the number split by a line break shows the bar", () => {
  assert.equal(showWorried(q("Call 1-800-222-\n6514 now.")), true);
});

test("no citations hide the bar", () => {
  assert.equal(showWorried([]), false);
});

test("a quote naming only the field centre hides the bar", () => {
  assert.equal(showWorried(q("Contact the AER field centre.")), false);
});

test("a longer number hides the bar", () => {
  assert.equal(showWorried(q("Call 1-800-222-65140.")), false);
});

test("a number followed by a figure still shows the bar", () => {
  assert.equal(showWorried(q("Call 1-800-222-6514 24 hours a day.")), true);
});
