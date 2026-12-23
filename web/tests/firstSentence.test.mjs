import assert from "node:assert/strict";
import { test } from "node:test";

import { firstSentence } from "../src/firstSentence.ts";

test("the head keeps its end mark and the body is the trimmed rest", () => {
  assert.deepEqual(firstSentence("Not found. See the manual.\nMore."), {
    head: "Not found.",
    body: "See the manual.\nMore.",
  });
});

test("a question mark and an exclamation mark end a sentence", () => {
  assert.equal(firstSentence("Really? Yes.")?.head, "Really?");
  assert.equal(firstSentence("Stop! Now.")?.head, "Stop!");
});

test("a decimal point does not end a sentence", () => {
  assert.deepEqual(firstSentence("Within 1.5 km of a home. Next 7.12 step."), {
    head: "Within 1.5 km of a home.",
    body: "Next 7.12 step.",
  });
});

test("a sentence end at the very end gives an empty body", () => {
  assert.deepEqual(firstSentence("Only one sentence."), {
    head: "Only one sentence.",
    body: "",
  });
});

test("no sentence end gives null", () => {
  assert.equal(firstSentence("No end mark here"), null);
  assert.equal(firstSentence("Ends with 1.5"), null);
});

test("e.g. and Dir. do not end a sentence", () => {
  assert.deepEqual(firstSentence("Not for sources, e.g. a vent. See next."), {
    head: "Not for sources, e.g. a vent.",
    body: "See next.",
  });
  assert.equal(
    firstSentence("Dir. 060 has no fee. Try S-30.")?.head,
    "Dir. 060 has no fee.",
  );
  assert.equal(firstSentence("See Dir.")?.head, "See Dir.");
});

test("i.e. does not end a sentence", () => {
  assert.equal(
    firstSentence("Sources, i.e. vents, count. Next.")?.head,
    "Sources, i.e. vents, count.",
  );
});
