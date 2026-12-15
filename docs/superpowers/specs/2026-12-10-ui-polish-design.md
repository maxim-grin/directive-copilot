# UI polish: basic styles and a theme switch

A deliberately small first pass. A full visual design (spacing, navigation,
cards, forms) is a later spec; this one gives the app a stylesheet and fixes
what hurts today.

## Intent

The app has no stylesheet. `web/index.html` holds about four inline rules
(color tokens, body font, a 40rem `main`, a footer); every button, input and
link is the browser default. In dark mode the default button is dark grey on
black and hard to see, and on the review page Approve, Edit and Reject look the
same. The theme follows the operating system with no way to override it.

## Evidence

Read from the code on `main`, 2026-12-10:

- Styles: `web/index.html` only. No `.css` file in `web/src`.
- Buttons: 13 `<button>` elements across `App.tsx`, `AskPage`, `LoginPage`,
  `AdminUsersPage`, `ReviewListPage`, `ReviewDetailPage` and `NoticeBanner`;
  none carries a class.
- Reviewer page: for each citation, `CitationView` repeats the source line, the
  PDF link, the "search for section" hint and the whole chunk
  (`ReviewDetailPage.tsx`); two quotes from one chunk print it twice.
- Queue excerpt: `copilot/routes/reviews.py` cuts the draft with `[:EXCERPT]`
  (200 characters), which can stop mid-word ("includ", "requi") with no
  ellipsis.

## Goals

- All styles live in one file, `web/src/styles.css`, imported from `main.tsx`.
  The inline `<style>` in `index.html` moves into it.
- Buttons have a clear default look in both themes, a blue primary style, a
  red style for Reject, a quiet style for secondary actions, a visible
  disabled state and a visible keyboard focus.
- Links and form controls (text input, textarea, select) are readable in both
  themes and show focus.
- An Auto / Light / Dark switch in the header. Auto follows the system; the
  choice is remembered in the browser.
- The reviewer page shows each chunk once, with every quote from it
  highlighted, and each directive's PDF link once.
- The queue excerpt is cut at a word and ends with an ellipsis when shortened.

## Non-goals and anti-goals

- No navigation or information-architecture redesign. Amended 2026-12-15 at the
  owner's request: a visual restyle (glass surfaces, rounded controls, fluid
  type) is in scope; see Visual direction.
- No CSS framework, no CSS-in-JS, no new dependency.
- No change to `AnswerCard`; the answer sources spec owns it, and this one must
  not make its merge harder.
- Anti-goal: colour as the only signal. Reject is also worded and placed
  distinctly; contrast is checked for text and focus rings in both themes.
- Anti-goal: a flash of the wrong theme on load.

## Approaches

- **Where the styles go.** The owner chose a separate CSS file over inline
  style attributes or a framework: `web/src/styles.css`, plain CSS with custom
  properties, classes named for roles (`btn`, `btn-primary`, `btn-danger`).
- **Theme switch.** Tokens already follow `prefers-color-scheme`. My call:
  keep that as the default and add a `data-theme="light|dark"` attribute on
  `<html>` for an explicit choice, stored in `localStorage` (guarded with
  try/catch), the same shape the platform's own pages use. The alternative, a
  class toggled in React state with no storage, forgets the choice on reload.
- **Avoiding a flash.** My call: set `data-theme` from storage in `main.tsx`
  before the first render. A one-line inline script in `index.html` would
  avoid even that, but no content-security policy is in the repo and the
  homelab's may forbid inline scripts, so the builder decides after checking.
- **Reviewer duplicates.** Group the reviewer page's citations by chunk id,
  as the asker's page groups by source; that grouping is the reviewer's own,
  because the reviewer needs chunk text and the asker does not.

## Design

- `web/src/styles.css`: tokens in `:root` (foreground, background, muted,
  border, accent, danger, focus, and a surface colour), light values on
  `:root`, dark values under `prefers-color-scheme: dark` guarded
  `:root:not([data-theme="light"])`, and again under `:root[data-theme="dark"]`,
  with `color-scheme` set to match. Then element rules for `button`, `a`,
  `input`, `textarea`, `select`, `mark`, `blockquote`, plus the existing
  `main` and `footer` rules.
- Button classes applied where the action's meaning is clear: primary on Ask,
  Approve and Log in; danger on Reject; the default elsewhere.
- `ThemeSwitch` component in the header: a three-state control with an
  accessible label; Auto removes the stored choice.
- `ReviewDetailPage`: group `item.citations` by `chunk_id`; one block per
  chunk showing the source line, the section hint, the chunk text with every
  quote of that chunk marked, and the list of its quotes with their
  checked or not-found notes. A directive's PDF link appears once on the page,
  in the first block of that directive. The keep/drop checkboxes for an edit stay one per
  citation.
- `copilot/routes/reviews.py`: `_excerpt(text: str) -> str` cuts at the last
  space before `EXCERPT` and adds `…`; a text of 200 characters or fewer is
  returned as is.

## Constraints

- The web gate is type-check, lint and build; the app has no test runner.
- The reviewer's `splitAtQuote` helper stays; it is extended, not rewritten,
  to mark several quotes in one chunk, and it must still show a quote that is
  not found as plain text.
- Docstrings and type hints on the new Python function; its test is a unit
  test with a full-sentence name.
- No secrets, no network calls added.

## Left to the builder

Colour values (contrast checked against WCAG AA for text and the focus ring in
both themes); class names; where the switch sits in the header; how to mark
overlapping quotes.

## Tests

Backend: `_excerpt` returns short text unchanged, cuts a long text at a word
with an ellipsis, handles a single 300-character word, and returns at most
201 characters. Web: type-check, lint and build pass; shown by hand in light,
dark and auto, with the system theme changed under auto, for the review list,
a review with two quotes from one chunk, and the login page; reported with
what was not checked in a browser.

## Visual direction (added 2026-12-15)

The owner asked for a modern, liquid look and for current web practice, checked
against Modern Web Guidance (dark-mode, dark-mode-toggle, color, typography,
motion, visual-effects, natural-interactions, css-layout, accessibility, forms,
responsive-table). All CSS, no new dependency.

- Tokens use `light-dark()` under `color-scheme: light dark`; `data-theme` only
  sets `color-scheme`. This replaces the duplicated dark token blocks above.
- Header and `main` are glass: translucent `--glass`, `backdrop-filter`, hairline
  edge, layered shadow. Background is static soft gradients (interpolated in
  oklab). Worst-case text contrast over any gradient tint is at least 6:1.
- Pill buttons with hover lift and press scale only under
  `prefers-reduced-motion: no-preference`; colour transitions stay on.
- No ambient animation: moving background content lasting over five seconds would
  need a pause control (WCAG 2.2.2).
- Opaque glass under `prefers-reduced-transparency` and `prefers-contrast: more`;
  forced-colors gets Canvas surfaces with a CanvasText edge.
- Fluid `h1` with `clamp()`, `text-wrap: balance` on headings, `pretty` on prose.
- Coarse pointers get 44px targets.
- Audit fixes: `color-scheme` meta, table captions and `scope`, labelled
  `for`/`id` fields, per-route titles, primary `nav`, skip link, no live region on
  "Loading…", cross-tab theme sync.
- Palette and shape follow the owner's reference (a Superdesign SaaS UI kit):
  warm cream background, forest-green accent, near-flat white cards with a
  hairline edge, 8px buttons and inputs, 12px header, serif headings
  (`ui-serif`, Georgia). The gradient tints stay very faint; dark mode is a
  green-tinted near-black. All text, link and button pairs checked at 4.9:1 or
  better at the worst tint behind the glass.
