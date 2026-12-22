import assert from "node:assert/strict";
import { test } from "node:test";

import { splitAtQuote } from "../src/splitAtQuote.ts";

const LIST = "within 24 hours if emissions\na)\nare causing odours,\nb)\nare";

/** Returns the marked parts, after checking that no text is lost or repeated. */
function marked(text, quotes) {
  const parts = splitAtQuote(text, quotes);
  assert.equal(parts.map((p) => p.text).join(""), text);
  return parts.filter((p) => p.hit).map((p) => p.text);
}

test("a quote with spaces marks text with line breaks", () => {
  assert.deepEqual(marked(LIST, ["emissions a) are causing odours, b)"]), [
    "emissions\na)\nare causing odours,\nb)",
  ]);
});

test("line breaks around a quote mark no extra space", () => {
  assert.deepEqual(marked(LIST, ["\nare causing odours,\n"]), [
    "are causing odours,",
  ]);
});

test("pattern characters in a quote are plain text", () => {
  const text = "more than 50 mol/kmol H2S (5%) needs a permit.";
  assert.deepEqual(marked(text, ["H2S (5%)"]), ["H2S (5%)"]);
  assert.deepEqual(marked(text, ["more than [...] permit"]), []);
  assert.deepEqual(marked(text, ["a permi.."]), []);
});

test("an empty or blank quote marks nothing", () => {
  assert.deepEqual(marked(LIST, ["", " \n "]), []);
});

test("overlapping quotes are marked once", () => {
  assert.deepEqual(marked(LIST, ["24 hours if", "hours if emissions"]), [
    "24 hours if emissions",
  ]);
});

test("the first letter's case, one ending mark and an exponent form are ignored", () => {
  const text = "The duty holder must vent under 900 m^3 a day, or flare.";
  assert.deepEqual(marked(text, ["the duty holder"]), ["The duty holder"]);
  assert.deepEqual(marked(text, ["under 900 m\u00b3 a day."]), [
    "under 900 m^3 a day,",
  ]);
  assert.deepEqual(marked(text, ["the duty HOLDER"]), []);
  assert.deepEqual(marked(text, ["must vent."]), ["must vent"]);
  assert.deepEqual(marked(text, ["."]), []);
});
