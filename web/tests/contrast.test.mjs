import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath, URL } from "node:url";

const css = readFileSync(
  fileURLToPath(new URL("../src/styles.css", import.meta.url)),
  "utf8",
);
// The light-dark() pairs live in one rule shared by :root and the dark-band blocks.
const root = [...css.matchAll(/(?:^|\n):root(?:,[^{]*)?\s*{([^}]*)}/g)]
  .map((m) => m[1])
  .join("\n");

// token -> [light, dark]; plain (non light-dark) values apply to both.
const tokens = {};
for (const [, name, value] of root.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) {
  const m = value.match(
    /^light-dark\(\s*(#[0-9a-f]{6})\s*,\s*(#[0-9a-f]{6})\s*\)$/i,
  );
  if (m) tokens[name] = [m[1], m[2]];
  else if (/^#[0-9a-f]{6}$/i.test(value.trim()))
    tokens[name] = [value.trim(), value.trim()];
}

const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
const pick = (name, i) => {
  assert.ok(tokens[name], `token --${name} missing or not a hex pair`);
  return tokens[name][i];
};
const check = (pairs, min) => {
  for (const [i, theme] of ["light", "dark"].entries())
    for (const [fg, bg] of pairs) {
      const r = ratio(pick(fg, i), pick(bg, i));
      assert.ok(
        r >= min,
        `${theme} --${fg} on --${bg} is ${r.toFixed(2)}, need ${min}`,
      );
    }
};

test("every text pair reaches 4.5 to 1 in light and dark", () => {
  check(
    [
      ["fg", "bg"],
      ["fg", "card"],
      ["muted", "card"],
      ["muted-2", "card"],
      ["accent", "card"],
      ["accent", "bg"],
      ["tag-fg", "tag"],
      ["button-fg", "button"],
      ["danger-fg", "danger"],
      ["danger", "card"],
      ["accent-fg", "accent"],
      ["focus", "card"],
    ],
    4.5,
  );
});

test("ui borders reach 3 to 1 on the card and the page in light and dark", () => {
  check(
    [
      ["border", "card"],
      ["border", "bg"],
    ],
    3,
  );
});

test("the band accent reaches 4.5 to 1 on the band in both themes", () => {
  check([["accent-on-band", "band"]], 4.5);
  const r = ratio(pick("accent", 1), pick("band", 1));
  assert.ok(r >= 4.5, `dark --accent on --band is ${r.toFixed(2)}`);
});
