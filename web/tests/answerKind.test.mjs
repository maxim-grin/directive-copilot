import assert from "node:assert/strict";
import { test } from "node:test";

import { answerKind, offTopicExample } from "../src/answerKind.ts";

const SORRY =
  "Sorry, I can't help with that. I answer questions about flaring.";

test("an answerable reply is an answer", () => {
  assert.equal(answerKind(SORRY, true), "answer");
});

test("an unanswerable reply with the opening is off-topic", () => {
  assert.equal(answerKind(SORRY, false), "off-topic");
});

test("any other unanswerable reply is not-found", () => {
  assert.equal(answerKind("I couldn't find that.", false), "not-found");
});

test("leading whitespace is ignored", () => {
  assert.equal(answerKind("\n  " + SORRY, false), "off-topic");
});

test("a curly apostrophe counts as a straight one", () => {
  assert.equal(
    answerKind("Sorry, I can\u2019t help with that.", false),
    "off-topic",
  );
});

test("the example is the text between the last pair of curly quotes", () => {
  assert.equal(
    offTopicExample("Sorry. For example: \u201cCan a site smell?\u201d"),
    "Can a site smell?",
  );
});

test("the example is the text between the last pair of straight quotes", () => {
  assert.equal(
    offTopicExample('Sorry "first" and then "Can a site smell?"'),
    "Can a site smell?",
  );
});

test("no quotes means no example", () => {
  assert.equal(offTopicExample("Sorry, no quotes."), null);
  assert.equal(offTopicExample('Sorry, one " quote.'), null);
});
