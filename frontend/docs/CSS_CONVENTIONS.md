# CSS Conventions (ElephantTavern frontend)

This project uses **bespoke Liquid Glass CSS** with design tokens — not Tailwind utilities for new UI.

## Design system (UI doctrine)

Use these rules on every new or touched surface. Prefer fixing the cause (wrong control / too many borders / instructional copy) over one-off overrides.

### Controls

| Control | Use |
|---------|-----|
| Select / dropdown | `CustomSelect` only (`.et-combobox` + `.et-studio-input--select` + `.et-select-arrow`). **No native `<select>`.** |
| Buttons | `GhostButton` / `PrimaryButton` (`.et-btn`, `.et-btn--ghost`, `.et-btn--primary`) |
| Text fields | Shared recessed inputs (`.et-studio-input`, `.et-ms-input`, `.et-home-deploy-search`, etc.) |
| Accordions | Leading chevron via `.et-select-arrow` (closed ≈ −90°, open ≈ 0°). Do **not** put a chevron next to a value column so it looks like a second dropdown. |

### Borders & separators

- Horizontal rules are **section separators only** (between panels / accordion groups).
- Do **not** draw borders between every row, field, or list item.
- Lists: transparent rows + `var(--state-hover-bg)` / `var(--state-selected-bg)`. Selected may use a stronger edge or fill, not a full card grid of boxes.

### Copy density

- No instructional paragraphs in the UI (“go to Studio → …”, “tap to…”, “rough estimates…”).
- Prefer short labels + placeholders. Extra detail belongs in `title` / aria, tour, or docs.
- Field labels name the control; they do not explain the product.
- No filler status chrome: hide internal flags (`sandbox_only`, raw `success`), uppercase eyebrow type chips, and opaque ids in user-facing lists.

### Hierarchy

- One job per section: one short title, controls, actions.
- Prefer spacing (`gap`, padding) over lines and hint text for separation.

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
