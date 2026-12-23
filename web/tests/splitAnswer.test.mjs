import assert from "node:assert/strict";
import { test } from "node:test";

import { splitAnswer } from "../src/splitAnswer.ts";

test("the first sentence is the lead when there is no blank line", () => {
  assert.deepEqual(splitAnswer("Yes, within 1.5 km. See 7.12 for more."), {
    lead: "Yes, within 1.5 km.",
    rest: "See 7.12 for more.",
  });
});

test("the first sentence is the lead when a blank line follows it", () => {
  assert.deepEqual(splitAnswer("Short.\n\nDetails.\n\nMore."), {
    lead: "Short.",
    rest: "Details.\n\nMore.",
  });
});

test("the body keeps its own paragraph breaks and a Windows blank line", () => {
  assert.deepEqual(splitAnswer("Short.\r\n\r\nA.\n\nB. C."), {
    lead: "Short.",
    rest: "A.\n\nB. C.",
  });
});

test("a lead of only Yes. or No. takes the next sentence", () => {
  assert.deepEqual(splitAnswer("No. Flaring is not allowed here. See 3.2."), {
    lead: "No. Flaring is not allowed here.",
    rest: "See 3.2.",
  });
  assert.deepEqual(splitAnswer("Yes.\n\nIt is allowed. More."), {
    lead: "Yes. It is allowed.",
    rest: "More.",
  });
});

test("Yes. or No. alone stays the lead when nothing follows", () => {
  assert.deepEqual(splitAnswer("No."), { lead: "No.", rest: "" });
  assert.deepEqual(splitAnswer("No. Not at all"), {
    lead: "No.",
    rest: "Not at all",
  });
});

test("Yes without a full stop is not special", () => {
  assert.equal(splitAnswer("Yes, it is. Next.")?.lead, "Yes, it is.");
});

test("e.g., i.e. and Dir. do not end the lead", () => {
  assert.equal(
    splitAnswer("Not for sources, i.e. a vent, e.g. a tank. Next.")?.lead,
    "Not for sources, i.e. a vent, e.g. a tank.",
  );
  assert.equal(
    splitAnswer("Dir. 060 has no fee. Next.")?.lead,
    "Dir. 060 has no fee.",
  );
});

test("a one-sentence answer is all lead", () => {
  assert.deepEqual(splitAnswer("Only this."), { lead: "Only this.", rest: "" });
});

test("no sentence end gives null so the answer is shown plain", () => {
  assert.equal(splitAnswer("No end mark here"), null);
  assert.equal(splitAnswer("One\n\nTwo"), null);
  assert.equal(splitAnswer(""), null);
});

test("a sentence that runs over a blank line is cut at the blank line", () => {
  assert.deepEqual(splitAnswer("Short answer\n\nDetails. More."), {
    lead: "Short answer",
    rest: "Details. More.",
  });
});

test("markup in the lead comes back as the same text", () => {
  assert.equal(splitAnswer("<b>Hi</b> **x**. More").lead, "<b>Hi</b> **x**.");
});

test("no text is lost except white space at the joins", () => {
  const text = "No.   It is fine, e.g. here.\n\nA.\n\n  B? C!";
  const s = splitAnswer(text);
  assert.equal(
    `${s.lead} ${s.rest}`.replace(/\s+/g, " "),
    text.replace(/\s+/g, " "),
  );
});
