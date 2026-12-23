import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, URL } from "node:url";

const web = fileURLToPath(new URL("..", import.meta.url));
const src = readFileSync(join(web, "src/styles.css"), "utf8");

// Vite's Lightning CSS turns light-dark() into variables that resolve where they
// are declared, so a block with its own color-scheme must declare the pairs too.
const sharing = [
  ...new Set(
    [...src.matchAll(/\n([^\n{}]+)\s*{[^}]*\bcolor-scheme:\s*(?:dark|light);/g)]
      .map((m) => m[1].trim())
      .filter((sel) => !sel.startsWith(":root")),
  ),
];

test("every block that sets its own color-scheme is found", () => {
  assert.deepEqual(sharing.sort(), [".hero", ".qbox-compact", "header"]);
});

test("the built CSS declares the colour pairs and keeps Light as light only", () => {
  const out = mkdtempSync(join(tmpdir(), "built-css-"));
  execFileSync(
    "npx",
    ["vite", "build", "--outDir", out, "--logLevel", "silent"],
    {
      cwd: web,
    },
  );
  const dir = join(out, "assets");
  const file = readdirSync(dir).find((f) => f.endsWith(".css"));
  const built = readFileSync(join(dir, file), "utf8");
  const rule = built.match(
    /([^{}]*){[^}]*--fg:var\(--lightningcss-light[^}]*}/,
  );
  assert.ok(rule, "no rule declares --fg as a light/dark pair");
  const selectors = rule[1].split(",").map((s) => s.trim());
  for (const sel of [":root", ...sharing])
    assert.ok(selectors.includes(sel), `${sel} does not declare the pairs`);

  // Lightning CSS writes "only light" as "light only"; plain "light" lets Safari repaint dark.
  assert.match(
    built,
    /:root\[data-theme=light\]{[^}]*color-scheme:light only/,
    "Light theme is not light only",
  );
});
