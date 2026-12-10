# Answer Sources Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The asker reads the answer first, with each source listed once and the quotes behind a closed disclosure.

**Architecture:** A pure function groups the existing `Citation[]` by directive and section; `AnswerCard` renders the groups. No API, schema or dependency change.

**Tech Stack:** React, TypeScript, native `<details>`.

**Spec:** `docs/superpowers/specs/2026-12-09-answer-sources-design.md`

## Global Constraints

- No API or schema change; `web/openapi.json` and `web/src/api/schema.d.ts` stay untouched. No new dependency, no test runner.
- Directives and sections in order of first appearance in `citations`; no relevance ordering.
- A link only when `source_url` starts with `https://`, with `target="_blank"` and `rel="noopener noreferrer"`.
- Exact copy: `Sources:`, `Directive 060 (PDF)`, `§3.2`, `Show the quoted text (N)`, `search for section S in the PDF`, `Source not among the retrieved text`.
- Everything stays text: no model output rendered as markup.
- The not-answerable branch and the cost line do not change. The reviewer's page does not change.
- The web gate is `make lint-web` and `npm --prefix web run build` (`npm --prefix web ci` first).
- Commit subjects at most 50 characters; push after every commit.

## Review Focus

- `citations: []` (a refusal): no `Sources:` line and no disclosure.
- Every citation has `directive === null`: no empty `Sources:` line; the disclosure still shows with its count.
- Known directive, `section === null`: no `§null` chip and no search hint; the quote still shows.
- Directives interleaved (017, 060, 017): two groups, 017 first, its quotes together.
- A long quote with line breaks keeps them and wraps inside the page.

No test runner exists, so each line above is checked by the scripts in the task.

---

### Task 1: Group citations and show each source once

**Files:**
- Create: `web/src/groupCitations.ts`
- Modify: `web/src/AnswerCard.tsx`

**Interfaces:**
- Consumes: `Citation` from `./api/client` (`quote: string`; `directive`, `edition`, `section`, `source_url`: `string | null`). Import it with `import type`, so Node can run the file.
- Produces:

```ts
export type SectionGroup = { section: string | null; quotes: string[] };
export type DirectiveGroup = {
  directive: string;
  edition: string | null; // first non-null
  url: string | null; // first https source_url
  sections: SectionGroup[];
};
export function groupCitations(citations: Citation[]): {
  directives: DirectiveGroup[];
  unsourced: string[]; // quotes with directive === null
};
```

Duplicate quotes are kept: `N` is `citations.length`.

- [ ] **Step 1: Write a scratch check** outside the repo (`$SCRATCH/group.check.ts`, not committed), importing `groupCitations` by absolute path

```ts
import assert from "node:assert/strict";

const c = (directive: string | null, section: string | null, quote: string, url: string | null = "https://x/d.pdf") =>
  ({ quote, directive, section, edition: "2026-01-01", source_url: url });

const got = groupCitations([
  c("017", "4.3.3.1", "a"),
  c("060", "6.3", "b", "http://x/d.pdf"),
  c(null, null, "n", null),
  c("017", "7.5.4.2", "d"),
  c("017", "4.3.3.1", "e"),
]);
assert.deepEqual(got.directives.map((d) => d.directive), ["017", "060"]);
assert.deepEqual(got.directives[0].sections, [
  { section: "4.3.3.1", quotes: ["a", "e"] },
  { section: "7.5.4.2", quotes: ["d"] },
]);
assert.equal(got.directives[0].url, "https://x/d.pdf");
assert.equal(got.directives[1].url, null);
assert.deepEqual(got.unsourced, ["n"]);
assert.deepEqual(groupCitations([]), { directives: [], unsourced: [] });
console.log("ok");
```

- [ ] **Step 2: Run** `node $SCRATCH/group.check.ts`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement `groupCitations`.**
- [ ] **Step 4: Run** it again. Expected: `ok`.
- [ ] **Step 5: Rewrite the citations block of `AnswerCard`**, keeping props and the rest of the component

Structure, shown only when `citations.length > 0`:
1. When `directives` is non-empty, one `<p>`: `Sources:`, then per directive the link (or plain text) `Directive {n} (PDF)` followed by one `<span>` chip `§{section}` per non-null section.
2. `<details>` (closed) with `<summary>Show the quoted text ({citations.length})</summary>`.
3. Inside, per directive: `<h4>Directive {n}, edition {edition ?? "unknown"}</h4>`; per section a `<p>` `§{section}: search for section {section} in the PDF` (or `Section unknown` when null) and its quotes as `<blockquote style={{ whiteSpace: "pre-wrap" }}>`.
4. Last, when `unsourced` is non-empty: `<h4>Source not among the retrieved text</h4>` and its quotes.

The `<h3>Citations</h3>` heading goes. Keys must be unique for duplicate quotes (index is fine; the list never reorders).

- [ ] **Step 6: Render the four samples** with a scratch script (run from `web/`, not committed): Vite's `createServer({ server: { middlewareMode: true }, appType: "custom" })`, `ssrLoadModule("/src/AnswerCard.tsx")`, `renderToStaticMarkup`. Samples: three quotes from 060 §3.2; the 017 §4.3.3.1 twice, §7.5.4.2 and 060 §6.3 draft; one citation; one with `directive: null`. Also `citations: []`. Read the markup and check: each link once per directive, each chip once, count `N`, no `null` or `undefined` text, no `Sources:` in the last two cases. Put the markup in the report and say it was not seen in a browser.
- [ ] **Step 7: Run** `make lint-web && npm --prefix web run build`. Expected: PASS. `git status` shows only the two files.
- [ ] **Step 8: Commit** `feat: list each answer source once`

## After release (owner)

Ask a question with several quotes; check the sources line, open the disclosure with the keyboard, and open the PDF link.
