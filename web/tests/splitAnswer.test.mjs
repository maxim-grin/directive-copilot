import assert from "node:assert/strict";
import { test } from "node:test";

import { splitAnswer } from "../src/splitAnswer.ts";

test("an answer with no blank line is all lead and has no rest", () => {
  assert.deepEqual(splitAnswer("One line\nstill the lead."), {
    lead: "One line\nstill the lead.",
    rest: null,
  });
});

test("a blank line ends the lead and the rest keeps its own paragraphs", () => {
  assert.deepEqual(splitAnswer("Short.\n\nDetails.\n\nMore."), {
    lead: "Short.",
    rest: "Details.\n\nMore.",
  });
});

test("a blank line of spaces and tabs splits", () => {
  assert.deepEqual(splitAnswer("Short.\n \t\nDetails."), {
    lead: "Short.",
    rest: "Details.",
  });
});

test("a Windows blank line splits", () => {
  assert.deepEqual(splitAnswer("Short.\r\n\r\nDetails."), {
    lead: "Short.",
    rest: "Details.",
  });
});

test("markup in the lead comes back as the same text", () => {
  assert.equal(splitAnswer("<b>Hi</b> **x**\n\nMore").lead, "<b>Hi</b> **x**");
});

test("an empty answer is an empty lead", () => {
  assert.deepEqual(splitAnswer(""), { lead: "", rest: null });
});
