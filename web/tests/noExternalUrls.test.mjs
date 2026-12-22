import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";

const root = fileURLToPath(new globalThis.URL("..", import.meta.url));
// The one https:// literal in src is a PDF-link guard, not a asset URL.
const allowed = new Set(["src/pages/ReviewDetailPage.tsx"]);

function tsxFiles(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return tsxFiles(p);
    return p.endsWith(".tsx") ? [p] : [];
  });
}

test("app files load no external https or font-host URLs", () => {
  const files = [
    "index.html",
    "src/styles.css",
    ...tsxFiles(join(root, "src")).map((p) => relative(root, p)),
  ];
  for (const f of files) {
    if (allowed.has(f)) continue;
    const text = readFileSync(join(root, f), "utf8");
    assert.doesNotMatch(
      text,
      /https:\/\/|\/\/fonts\./,
      `${f} references an external URL`,
    );
  }
});

test("every font-face src points to a file under public/fonts", () => {
  const css = readFileSync(join(root, "src/styles.css"), "utf8");
  const urls = [
    ...css.matchAll(/@font-face\s*{[^}]*?url\(\s*["']?([^)"']+)["']?\s*\)/g),
  ].map((m) => m[1]);
  assert.ok(urls.length >= 5, "expected five @font-face rules");
  for (const u of urls) {
    assert.match(u, /^\/fonts\//, `${u} is not under /fonts/`);
    assert.ok(existsSync(join(root, "public", u)), `${u} missing`);
  }
});
