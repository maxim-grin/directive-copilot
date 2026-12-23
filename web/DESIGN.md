# Web design rules

One stylesheet, `src/styles.css`. These rules keep new screens consistent.

## Tokens

- Colour comes from CSS variables only (`--fg --bg --card --muted --muted-2 --border --surface --accent --button --tag --band --danger --focus`). Never a literal hex in a component. Values use `light-dark()`; the theme switch only sets `color-scheme`. A block that sets its own `color-scheme` (the header, hero and compact box) must be in the selector list that declares the pairs; `tests/builtCss.test.mjs` checks the built CSS. The Light theme sets `color-scheme: only light` so Safari's Adaptive Dark Mode leaves it alone; the same test checks that.
- Two accents are allowed: orange (`--button`) for buttons, `--accent` for links. Plus the red used for Reject. No other brand colours.
- The band (`--band`, #0d1526 in both themes) is a flat dark strip with a few stars and a low horizon, drawn as gradient-free SVG. No other gradients, blur or transparency.
- Every text, link and button pair must reach 4.5:1; UI borders 3:1. `tests/contrast.test.mjs` checks the tokens.

## Type and space

- Two self-hosted families, woff2 from the image: Bricolage Grotesque (`--font-display`, 600 and 800) for the wordmark, headlines and the short answer; Inter (`--font-body`, 400, 500, 600) for everything else. No third-party requests, ever.
- Spacing on a 0.25rem step (4px multiples); radius 1.5rem (`--radius-card`) for cards, pills (`--pill`) for the question box, buttons and chips.
- Touch targets are at least 44px (`--tap`), always.
- Hierarchy comes from type size and whitespace first, borders second.

## Components

- Buttons: `btn` plus one of `btn-primary` (the main action on a screen, one per screen), `btn-danger` (Reject), `btn-quiet` (secondary), or none.
- Forms: `form.stack` (label above a full-width control). Every control has a `<label for>`.
- Tables: wrap in `.table-wrapper` with a `<caption class="visually-hidden">` and `scope="col"` headers.
- Motion only under `prefers-reduced-motion: no-preference`; no ambient animation.

## Every screen shows its boring states

Loading, empty, error and a 375px-wide layout. Check each in light and dark before calling a screen done.

## Verify by looking

Render the page, screenshot light and dark at 1000px and 375px, and fix what looks wrong. Passing `make check-web` does not tell you the page looks right.
