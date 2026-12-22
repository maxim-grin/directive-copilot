# Prairie night: a new look for the web app

Status: Agreed; the plan records the answers to the open points. #73 (plain answers) has merged, and this builds on how it shows answers.
Date: 2026-12-20

## Why

The current look reads as plain and homemade: one narrow card for everything, a beige background with a system font, and answers whose short version doesn't stand out. The owner chose direction D, "Prairie night", from a design canvas of six options, plus its other screens (D2 to D5).

Design canvas: https://claude.ai/artifact/FPdj4k33CNAc2fxoTWcBUc (artboards D, D2, D3, D4, D5).

## The look

- **Two zones.** A dark night-sky band at the top (#0d1526) with a few small stars and a low rolling horizon drawn in SVG, then a warm light page (#f6f4f1). The answer card overlaps the band's lower edge.
- **No subject pictures.** No flare, flame or equipment drawings: the app will cover more directives later. The small derrick on the horizon may go too if it looks out of place.
- **Type.** Bricolage Grotesque (600, 800) for the wordmark, headlines and the short answer; Inter (400, 500, 600) for everything else. Self-host both (woff2 files committed under `web/public/fonts/`, so they are in the image), so the app makes no calls to Google Fonts.
- **Colour.** Ink #16181d, muted text #3b3f47 and #6b6f78, card #ffffff, one accent orange #ff7a1a (buttons) with #c2410c for links and #ffedd5 for tags. Check every text pair for 4.5:1 contrast.
- **Shapes.** Cards 24 px radius with a soft shadow; pills (999 px) for the question box, buttons and question chips; touch targets at least 44 px.

## Screens

- **Ask, before a question (D, top).** Wordmark and nav in the band; a large headline; one line on what the app does; the question box as a wide pill with an orange Ask button. Keep the random example from #69 as a chip.
- **Answer (D).** After asking, the band shrinks to the compact header: wordmark, the question box, nav. The answer card shows:
  - the question, quoted, small and muted
  - a tag with the directive and section
  - the short answer (#73's first paragraph) in Bricolage 800, about 34 px
  - the details in Inter
  - a dark "Worried?" bar with the AER field centre and 1-800-222-6514, only when a quote the answer cites contains 1-800-222-6514 (never on every answer; the plan has the measurement)
  - "The exact words": each quote in its own block, plus the PDF link (no highlighting: the answer page has only the quote)
  - "Try asking" chips under the card: the app's existing example questions, not ones made for each answer
  - the cost line (tokens and dollars), kept as small muted print
- **Waiting for review (D2).** "A person is checking this answer", one line on why, four steps (received, drafted, a person reviews it, answer appears), and a link to Your questions. No promised review time.
- **Nothing found (D3).** The first sentence of the answer ("I couldn't find … in the directives") as the headline, then the rest as body text, even without a blank line and a short "Why no answer?" panel: "I only say what the directives' own text supports. When nothing in them answers your question, I say so instead of guessing." No chips. Nothing about whether local rules exist.
- **Off-topic (D4).** #73's approved off-topic text: its fixed opening sentence as the headline, the rest as body text, and its example question as a chip that fills the box.
- **Phone (D5).** The compact header with a menu button; the answer card at the top; the quotes folded under "The exact words (n)"; the question box fixed at the bottom.

The other pages (Your questions, the run page, the reviewer pages, sign-in) take the same tokens, header and card style. No new features there.

## Must keep

- Light, dark and auto themes. Dark: the page goes to the band's navy family, cards to a lighter navy, text to #f5f1ea; the band stays as it is. The dark tokens are in the plan.
- Everything #73 added: the short answer from splitAnswer, plain display for answers with no blank line.
- Accessibility as today or better: real buttons and links, labels on inputs, visible focus, reduced motion respected, no colour-only meaning.
- The version in the footer.

## Out of scope

- New features, new pages or new data.
- Changes to answers, prompts, search or the eval.

## Checking it

- Screenshots of each screen in light and dark, at 1280 px and 390 px, attached to the PR.
- `make lint-web` and the web tests pass.
- The owner clicks through the live app after release.
