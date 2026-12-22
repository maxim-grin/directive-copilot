# Prairie night Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the web app the "Prairie night" look of the spec, without changing answers, prompts, search, the eval or the API.

**Architecture:** One stylesheet of tokens (light and dark) plus small components: a `Band` (SVG sky and horizon), a shared `QuestionBox`, and an `AnswerCard` rebuilt around #73's short answer. Pure helpers (`worried`, `answerKind`, a contrast check on the tokens) carry the rules and get node tests; the rest is checked by screenshots.

**Tech Stack:** React 19, react-router, Vite, one `styles.css`, `node --test` for `.mjs` tests, self-hosted woff2 fonts.

**Spec:** `docs/superpowers/specs/2026-12-20-prairie-night-design.md`

**#73 has merged** (d3ee9ad, record 0035). `web/src/AnswerCard.tsx`, `AnswerText.tsx` and `splitAnswer.ts` are as it left them; this branch has main merged in.

## What the spec check found

Against `web/` on main (d3ee9ad, after #73) and the 0034 baselines. The owner's answers to the open points are at the end.

1. **`web/DESIGN.md` forbids the spec.** It says one calm-blue accent, no gradients, no web fonts, `system-ui`, no literal hex in a component, no ambient animation. Task 1 rewrites it in the same PR. The SVG band must take its colours from tokens (`currentColor`, `var(--band-*)`), not hex.
2. **Orange fails contrast with white text.** White on #ff7a1a is 2.61:1. Ink #16181d on it is 6.81:1, so buttons get ink text. Also: #c2410c on #ffedd5 is 4.52:1 (passes, barely); #c2410c on the band #0d1526 is 3.52:1 (fails), so links inside the band need a lighter token; #6b6f78 on #f6f4f1 is 4.59:1 (passes, barely, and only on the page; use it on white or the page, never smaller than the body size).
3. **The "Worried?" rule cannot be "a section that names who to contact".** The API sends a citation's `directive`, `section` and `quote`, not the chunk. And "field centre" appears in 17 sections of Directive 060, nearly all of them duties of the operator ("must notify the field centre"). Only 060 2.2 item 2 holds the 24-hour number, and Appendix 2 lists the offices. In the 0034 baselines, a quote containing "field centre" shows up in `flare-any-rules`, `notify-well-test-sour` and `notify-well-test-sweet` (operator questions) as well as `flare-who-to-contact`; a quote containing "1-800-222-6514" appears only in `flare-who-to-contact` (5 of 116 answered attempts). Rule in Task 5, confirmed.
4. **No field tells off-topic from nothing-found.** Both are `answerable: false`. D3 and D4 look different, so something must decide. Task 6 assumes the answer's first words (the approved off-topic text), pinned by a Python test. Decision 2.
5. **No data behind "Neighbours also ask" and D3's "related question chips".** The only question list in the app is the six `EXAMPLES` in `AskPage.tsx`. Decision 3.
6. **"Matched words highlighted" has nothing to highlight.** The reviewer page marks the quote inside the chunk (`splitAtQuote`); the customer page only has the quote. Decision 4.
7. **The question box is a 4-row textarea** with a 10 to 500 character rule and a counter. A pill suggests one line. Task 4 keeps the limits and the counter, and grows the box with its text.
8. **The header must hold the question box after asking**, but the question and result live in `AskPage` state, and `RunPage` (`/runs/:id`) has no box. Task 4 moves both into one shared provider.
9. **`AnswerCard` today** has a hard-coded "I can help with measurement (Directive 017)…" paragraph for `answerable: false` and a cost line (tokens and dollars) the spec's card omits. Decisions 5 and 6.
10. **Touch targets** are 44 px only under `(pointer: coarse)`; the spec asks for 44 px always. Nav links and the theme switch are about 24 px high on a desktop today.
11. **Screenshots need states** (held, nothing found, off-topic, a who-to-contact answer) and the repo has no browser tooling. Task 8 uses a throwaway script outside the repo and adds no dependency.
12. **#73's `.lead` class is global.** `AnswerText` puts `.lead` (weight 600 only) on the first paragraph, and the reviewer's Draft answer uses `AnswerText` too. Task 5 must scope the 34 px Bricolage style to the answer card (for example `.answer-card .lead`) and leave the reviewer page at body size; Task 7 checks it.
13. **Refusals have no reliable blank line, and first paragraphs run long** (68 words in the #73 runs). So the D3 and D4 headlines do not come from `splitAnswer`. Task 6 uses a pure helper that takes the first sentence as the headline and the rest as body text, even without a blank line.
14. **The "Worried?" rule was re-measured on the four #73 runs.** It fired on `flare-who-to-contact` in 11 of 12 attempts and on no other case. The numbers in its section come from the 0034 baselines; these confirm them.

## Global Constraints

- Two zones: dark band #0d1526 with a few small stars and a low rolling horizon in SVG, then a warm light page #f6f4f1. The answer card overlaps the band's lower edge.
- No subject pictures: no flare, flame or equipment drawings. The small derrick may go.
- Type: Bricolage Grotesque 600 and 800 for the wordmark, headlines and the short answer; Inter 400, 500 and 600 for everything else. Self-hosted woff2 in the image; no calls to Google Fonts.
- Colour: ink #16181d; muted #3b3f47 and #6b6f78; card #ffffff; accent orange #ff7a1a for buttons; #c2410c for links; #ffedd5 for tags. Every text pair 4.5:1 (UI borders 3:1).
- Shapes: cards 24 px radius with a soft shadow; pills (999 px) for the question box, buttons and chips; touch targets at least 44 px.
- Keep: light, dark and auto themes; #73's short answer from `splitAnswer` and plain display for answers with no blank line; real buttons and links, labels on inputs, visible focus, reduced motion, no colour-only meaning; the version in the footer.
- Out of scope: new features, pages or data; changes to answers, prompts, search or the eval.
- Done means: screenshots of each screen in light and dark at 1280 px and 390 px attached to the PR; `make lint-web` and the web tests pass.

## Dark tokens (proposed, contrast measured)

The band stays #0d1526 in both themes. Values for `light-dark(light, dark)`; the left column is the contrast of the dark value on its usual background.

| Token | Dark value | Contrast |
| --- | --- | --- |
| `--bg` (page) | #111a2e | fg 15.4 |
| `--card` | #1a2540 | fg 13.5 |
| `--surface` (chips, switch) | #243152 | fg 11.4 |
| `--fg` | #f5f1ea | as above |
| `--muted` | #b9c0cf | 8.3 on card |
| `--muted-2` (small print) | #9aa3b6 | 6.0 on card |
| `--accent` (links) | #ffa05c | 7.6 on card, 9.1 on the band |
| `--button` / `--button-fg` | #ff7a1a / #16181d | 6.8 |
| `--tag` / `--tag-fg` | #3b2a1d / #ffc9a0 | 9.2 |
| `--border` (UI edges) | #7d8aa5 | 4.4 on card, 5.0 on page |
| `--hairline` | #2a3754 | decorative |
| `--focus` | #ffb877 | 9.0 on card |
| `--danger` | #f0907e (as today) | 6.5 on card |

The card is only 1.14:1 against the page, so cards keep a 1 px hairline in dark. Light values are the spec's: `--bg` #f6f4f1, `--card` #ffffff, `--fg` #16181d, `--muted` #3b3f47, `--muted-2` #6b6f78, `--accent` #c2410c, `--button` #ff7a1a with `--button-fg` #16181d, `--tag` #ffedd5 with `--tag-fg` #7c2d12 (to be measured by Task 1's test; adjust if it fails). `--border` and `--danger` stay as today's light values.

## The "Worried?" rule

Show the bar when **a quote the answer cites contains the 24-hour number `1-800-222-6514`** (matched on the digits, so spacing and dash variants count). It never shows on a refusal, which cites nothing. The bar's text and number are then backed by the citation shown on the same card, which keeps "answers come only from retrieved chunks" true for the one regulatory number the UI states.

Measured on 0034's baselines: it fires on `flare-who-to-contact` only (3 of 3 answered attempts in run 1, 2 of 2 in run 2), and on no operator question. It misses an answer to a "who do I call" question that cites 2.2 or Appendix 2 but not the sentence with the number; that is acceptable (no bar, the answer still shows) and the eval's `neighbour-who-to-report` should be read for it when the code lands.

Implemented as `web/src/worried.ts`: `export function showWorried(citations: { quote: string }[]): boolean`.

## File Structure

- `web/src/styles.css`: tokens, type, shapes (modify, large).
- `web/DESIGN.md`: rewritten rules (modify).
- `web/public/fonts/`: Bricolage Grotesque and Inter woff2 plus their OFL licence texts (create).
- `web/index.html`: font preloads (modify).
- `web/src/Band.tsx`: the SVG sky and horizon, `compact` prop (create).
- `web/src/AskState.tsx`: provider holding the question, result, failure and `ask()` (create; moved out of `AskPage`).
- `web/src/examples.ts`: the example questions, moved out of `AskPage` (create).
- `web/src/QuestionBox.tsx`: the pill, counter and Ask button (create).
- `web/src/AnswerCard.tsx`, `AnswerText.tsx`: rebuilt (modify).
- `web/src/worried.ts`, `answerKind.ts`: pure rules (create).
- `web/src/WaitingCard.tsx`: D2 (create).
- `web/tests/contrast.test.mjs`, `worried.test.mjs`, `answerKind.test.mjs`, `noExternalUrls.test.mjs` (create).
- `tests/test_off_topic_prefix.py`: pins the web's off-topic prefix to `copilot/graph.py` (create).

### Task 1: Tokens, type scale and the rules file

**Files:** Modify `web/src/styles.css`, `web/DESIGN.md`. Test: `web/tests/contrast.test.mjs`.

**Interfaces:** Produces the tokens named in the dark-token table, plus `--band`, `--radius-card: 1.5rem`, `--pill: 999px`, `--tap: 2.75rem`, `--font-display`, `--font-body`.

- [x] **Step 1: Write `web/tests/contrast.test.mjs`.** It reads `styles.css`, parses each `--token: light-dark(a, b)` of `:root`, and asserts, for both halves: `fg/bg`, `fg/card`, `muted/card`, `muted-2/card`, `accent/card`, `accent/bg`, `tag-fg/tag`, `button-fg/button` at least 4.5; `border/card` and `border/bg` at least 3; and the dark `accent/band` at least 4.5. Test names are sentences, e.g. `test("every text pair reaches 4.5 to 1 in light and dark")`.
- [x] **Step 2: Run `cd web && npm test`; expect FAIL** (the new tokens do not exist).
- [x] **Step 3: Rewrite the `:root` tokens** to the spec's light values and the dark table above, keeping `light-dark()` and the `color-scheme` switch. Fix any pair the test rejects by moving the token, never by lowering the bar.
- [x] **Step 4: Rewrite `web/DESIGN.md`:** two accents allowed (orange for buttons, `--accent` for links), the band and its gradient-free SVG, the two self-hosted families, no literal hex in components, radius 1.5rem cards and pills, 44 px targets always, "no third-party requests" kept. Keep "Every screen shows its boring states" and "Verify by looking".
- [x] **Step 5: Run `make lint-web`; expect PASS. Commit** `feat: add prairie night tokens`.

### Task 2: Self-hosted fonts

**Files:** Create `web/public/fonts/*`; modify `web/src/styles.css` (`@font-face`), `web/index.html` (preload of the two files above the fold). Test: `web/tests/noExternalUrls.test.mjs`.

- [x] **Step 1: Write the test:** no `https://` or `//fonts.` in `web/index.html`, `web/src/styles.css` or any `web/src/**/*.tsx` except the AER PDF links already in the code (allow-list by file), and every `src: url(...)` in `@font-face` points to an existing file under `web/public/fonts/`.
- [x] **Step 2: Run; expect FAIL.**
- [x] **Step 3: Add the files:** Latin subset woff2 of Bricolage Grotesque (600, 800) and Inter (400, 500, 600), with each family's OFL licence text beside it; `font-display: swap`; a fallback stack of `system-ui` so the layout holds before the files load. Record the total size in the PR (budget: under 150 kB).
- [x] **Step 4: Run `make lint-web` and `cd web && npm run build`; expect PASS. Commit** `feat: self-host the two fonts`.

### Task 3: The band, header and footer

**Files:** Create `web/src/Band.tsx`; modify `web/src/App.tsx` (`Header`, footer), `styles.css`.

**Interfaces:** `Band({ compact }: { compact: boolean })`, decorative (`aria-hidden`, no text); `Header` takes `compact` from the route and the ask state (Task 4): full on `/` before a question, compact everywhere else.

- [x] **Step 1: Build `Band`** with about 12 stars and the horizon as inline SVG using `currentColor` and tokens only; stars do not move. Decide whether the derrick stays after looking at it in a screenshot.
- [x] **Step 2: Header:** wordmark, nav, user and log out, theme switch. Below 40 rem the nav and user fold behind a real `<button aria-expanded aria-controls>` menu; focus returns to the button on close; Escape closes it. Keep the skip link and `header nav` landmark names.
- [x] **Step 3: The card overlaps the band's lower edge** with a negative margin on `main`; at 1280 px the content column is 40 rem to 48 rem.
- [x] **Step 4: Footer** keeps `v{version}` and the demo disclaimer.
- [x] **Step 5: `make lint-web`; look at both themes at 1280 and 390 px. Commit** `feat: add the band and the new header`.

### Task 4: The question box and shared ask state

**Files:** Create `web/src/AskState.tsx`, `web/src/QuestionBox.tsx`; modify `web/src/pages/AskPage.tsx`, `RunPage.tsx`, `App.tsx`.

**Interfaces:** `AskState` exposes `{ question, setQuestion, pending, result, failure, ask(): void, reset(): void }`; `QuestionBox({ variant: "hero" | "compact" })`.

- [x] **Step 1: Move** the state and `submit` of `AskPage` into `AskState`, unchanged in behaviour: 10 to 500 characters, the 429, 502 and 422 messages, `markSeen` untouched.
- [x] **Step 2: `QuestionBox`:** label kept (visually hidden in the compact variant), `maxLength` 500, the counter, a pill that grows to at most 6 lines, orange Ask button, `Enter` submits and `Shift+Enter` adds a line. The random example stays as a chip that fills the box.
- [x] **Step 3: Compact variant in the header** after a question or on `/runs/:id`; asking from there navigates to `/` and shows the result. On a phone the compact box is fixed at the bottom with `padding-block-end: env(safe-area-inset-bottom)`, the page gets matching bottom padding, and it hides while the menu is open.
- [x] **Step 4: `make lint-web` and a manual run of the three failure messages. Commit** `feat: add the pill question box`.

### Task 5: The answer card and the "Worried?" bar

**Files:** Create `web/src/worried.ts`, `web/tests/worried.test.mjs`; modify `AnswerCard.tsx`, `AnswerText.tsx`, `styles.css`.

**Interfaces:** `showWorried(citations: { quote: string }[]): boolean`.

- [x] **Step 1: Write `worried.test.mjs`:** true for a quote with `1-800-222-6514`, and with `1 800 222 6514` and `1‑800‑222‑6514` (non-breaking hyphen); false for no citations, for a quote that only says "field centre", and for a quote with `800-222-65140`.
- [x] **Step 2: Run; expect FAIL. Step 3: Implement** by stripping non-digits from each quote and testing for `18002226514` not followed by another digit. **Step 4: Run; expect PASS.**
- [x] **Step 5: Rebuild the card:** the question quoted small and muted (RunPage's `h1` stays the page heading, visually the short answer is the card's lead), a tag with directive and section, the lead from `splitAnswer` in Bricolage 800 at about 34 px (clamped on a phone), the details in Inter, the dark bar (field centre, the number as a `tel:` link) when `showWorried`, "The exact words" blocks with the PDF link, the cost line as small muted print, and "Try asking" chips made from `AskPage`'s examples (move the list to `web/src/examples.ts`, shared; show up to three, not the one already in the box; a chip fills the box). An answer with no blank line still shows as one block. The card keeps `<section>` and heading levels.
- [x] **Step 6: Phone:** the quotes sit in a `<details>` titled "The exact words (n)"; at 1280 px they are open.
- [x] **Step 7: `make lint-web`. Commit** `feat: rebuild the answer card`.

### Task 6: Waiting, nothing found and off-topic

**Files:** Create `web/src/answerKind.ts`, `web/src/firstSentence.ts`, `web/tests/firstSentence.test.mjs`, `web/src/WaitingCard.tsx`, `web/tests/answerKind.test.mjs`, `tests/test_off_topic_prefix.py`.

**Interfaces:** `answerKind(answer: string, answerable: boolean): "answer" | "not-found" | "off-topic"`; `export const OFF_TOPIC_PREFIX = "Sorry, I can't help with that."`; `firstSentence(text: string): { head: string; body: string } | null` in `web/src/firstSentence.ts`.

- [ ] **Step 1: Tests.** Node, `answerKind`: answerable gives "answer"; unanswerable starting with the prefix gives "off-topic"; any other unanswerable gives "not-found"; leading whitespace is ignored; `’` and `'` count as the same, so a reply starting "Sorry, I can’t help with that." (a real reply at cee2287) is off-topic. Node, `firstSentence`: splits at the first `.`, `?` or `!` followed by whitespace; no split inside `1.5 km` or `7.12`; the head keeps its end mark and the body is the trimmed rest; a sentence end at the very end of the text gives that sentence as the head and an empty body; no sentence end anywhere gives null. Python: the prefix in `web/src/answerKind.ts` is the start of `copilot.graph._OFF_TOPIC_ANSWER` once `’` is read as `'` (read the file as text; no browser).
- [ ] **Step 2: Run; expect FAIL. Step 3: Implement. Step 4: Run; expect PASS.**
- [ ] **Step 5: `WaitingCard` (D2):** for `pending_review` (and `running` for a customer): "A person is checking this answer", one line on why (answers that look doubtful are reviewed), four steps with the current one marked in text as well as colour (`aria-current="step"`), a link to Your questions, and no time. `rejected`, `expired`, `failed` keep today's words.
- [ ] **Step 6: Nothing found (D3):** the headline is `firstSentence(answer).head` (the "I couldn't find … in the directives" sentence) and the rest is body text, with or without a blank line; if `firstSentence` returns null, show the whole answer as plain body text and no headline. No chips, and the "Why no answer?" panel with the owner's text (decision 4); nothing about local rules. Remove the hard-coded "I can help with measurement…" paragraph.
- [ ] **Step 7: Off-topic (D4):** the fixed opening sentence (`firstSentence(answer).head`) is the headline and the rest is body text. A chip fills the box with the quoted example: the text between the last pair of quotes, curly (`“ ”`) or straight, and tested for both; if none, no chip.
- [ ] **Step 8: `make lint-web`; `uv run pytest tests/test_off_topic_prefix.py`. Commit** `feat: add the waiting and no-answer cards`.

### Task 7: The other pages

**Files:** `LoginPage.tsx`, `QuestionsPage.tsx`, `ReviewListPage.tsx`, `ReviewDetailPage.tsx`, `AdminUsersPage.tsx`, `styles.css`.

- [ ] **Step 1:** Take the tokens, header and card style; the sign-in form sits in a card on the band; tables keep `.table-wrapper` and horizontal scroll at 390 px; reviewer and admin screens keep every control and label. No new features. The reviewer page still marks the quote inside the chunk, so the existing `--mark` token stays in `styles.css` unchanged; the new tokens do not touch it.
- [ ] **Step 2:** Check each screen's empty, loading and error states in both themes (DESIGN.md rule). **Commit** `feat: restyle the other pages`.

### Task 8: Screenshots and the PR

- [ ] **Step 1:** Outside the repo (`/tmp` or the scratchpad), a script drives a headless browser against `vite dev` with the API mocked (fixtures for: Ask before a question, an answer with the bar, an answer without it, held, nothing found, off-topic, Your questions, sign-in, a reviewer page). No dependency is added to `web/package.json`.
- [ ] **Step 2:** Screenshots of every screen in light and dark at 1280 px and 390 px, attached to the PR; look at each one and fix what looks wrong.
- [ ] **Step 3:** `make check-web` passes; `gh pr ready`. The owner clicks through the live app after release.

## Review Focus

1. A citation quote with the number split by a line break or a non-breaking hyphen must still show the bar (Task 5, step 1).
2. A very long short answer (the model ignores the 40 words) must not break the 34 px headline on a phone: clamp and wrap (Task 5, step 5; check in a screenshot with a 90-word lead).
3. An answer with no blank line (every stored run) keeps one plain block (Task 5, step 5).
4. The fixed box on a phone must not cover the last quote or the footer, nor jump when the on-screen keyboard opens (Task 4, step 3; check at 390 px).
5. Dark mode with "Auto": the first paint must not flash light; `theme-init.js` stays blocking and the band is dark in both (Task 3).

## Decisions (the owner's answers)

1. Fonts: commit the woff2 files.
2. Off-topic is told from nothing-found by the approved text's opening, pinned by the Python test.
3. The answer card's chips are the existing examples, labelled "Try asking". The nothing-found card has no chips.
4. No highlighting. The "Why no answer?" panel reads: "I only say what the directives' own text supports. When nothing in them answers your question, I say so instead of guessing."
5. The cost line stays, small and muted.
6. The hard-coded `answerable: false` heading and "I can help with measurement…" paragraph go.
7. The "Worried?" rule: a cited quote contains 1-800-222-6514.
8. Reviewers and admins: all nav and the user name fold behind the phone menu button.
9. No Content-Security-Policy is set by the homelab ingress or the app, so same-origin fonts need no change.
