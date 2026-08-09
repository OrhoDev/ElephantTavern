# CSS Conventions (ElephantTavern frontend)

This project uses **bespoke Liquid Glass CSS** with design tokens — not Tailwind utilities for new UI.

## Tokens

- **Spacing:** `--space-1` … `--space-6` in `src/styles/tokens.css`
- **Z-index:** `--z-base`, `--z-raised`, `--z-sticky`, `--z-drawer`, `--z-modal`, `--z-overlay`, `--z-toast`
- **Colors / surfaces:** `:root` variables in `src/index.css`

Always prefer tokens over raw `px` or magic `z-index` values in new code.

## Class naming

Use feature-prefixed blocks:

| Prefix | Area |
|--------|------|
| `.et-*` | Shared ElephantTavern UI |
| `.wing-*` | Play chrome wings / drawers |
| `.cc-*` | Chat chrome components |

Avoid new global tag selectors (`input`, `h1`, bare `button`) and unscoped rules like `.setup-card h1`.

## Tailwind

`@tailwind` remains in `index.css` for legacy compatibility. **Do not add new Tailwind utility classes in JSX.** Run `npm run css:purge-report` before removing Tailwind from the build.

## Stylelint

Run `npm run css:lint` on changed CSS. New files should not introduce bare type selectors or z-index without a `var(--z-*)` token.

## Z-index migration

Replace ad-hoc values incrementally:

- Hover hacks (`z-index: 10`) → `var(--z-sticky)`
- Drawers / side panels → `var(--z-drawer)`
- Modals → `var(--z-modal)`
- Full-screen overlays → `var(--z-overlay)`
- Toasts → `var(--z-toast)`
