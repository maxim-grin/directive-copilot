# Web design rules

One stylesheet, `src/styles.css`. These rules keep new screens consistent.

## Tokens

- Colour comes from CSS variables only (`--fg --bg --muted --border --surface --accent --danger --focus`). Never a literal hex in a component. Values use `light-dark()`; the theme switch only sets `color-scheme`.
- One accent (forest green) plus the red used for Reject. No other brand colours.
- Every text, link and button pair must reach 4.5:1 at the worst tint behind the glass; UI borders 3:1.

## Type and space

- Body: `system-ui`. Headings (`h1`, `h2`): `ui-serif` / Georgia, weight 600. No web fonts: the app makes no third-party requests.
- Spacing on a 0.25rem step (4px multiples); radius 0.5rem for controls, 0.75rem for the header, 1rem for cards.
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
