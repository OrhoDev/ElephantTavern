# CSS custom properties (design tokens)

Quick map of where variables live before a styling pass. Hex/rgba literals marked with `/* TODO: token */` in source are candidates to fold into this system.

## Global (`src/styles/tokens.css`, `:root`)

| Token | Role |
| --- | --- |
| `--color-black`, `--color-white` | Base ink/paper |
| `--color-bg`, `--color-hud` | App backgrounds |
| `--space-gap` | Small spacing unit |
| `--border-default`, `--border-thick` | Comic borders |
| `--shadow-comic`, `--shadow-comic-sm` | Comic offsets (mostly stripped in Phase 6) |
| `--font-body-manga`, `--font-caption-manga`, `--font-heading-manga` | Narrative / manga typography |
| `--font-sans`, `--font-mono` | UI chrome |
| `--nav-height` | Global top nav |

## Accuracy / readable mode (`src/styles/reset.css`)

Under `[data-font-mode='readable']`, the three manga font variables are overridden with **Inter / system stacks** so body copy stays legible.

## Play shell (`src/components/play/chat.css`, `.app-shell--play`)

Defines play-specific palette and layout tokens used across play UI:

- `--play-surface`, `--play-accent`, `--play-accent-dim`, `--play-accent-soft`
- `--play-fg`, `--play-fg-dim`
- `--play-chat-max`, `--play-tab-h`
- `--term-border`, `--term-fg`, `--term-dim` (terminal-style chrome; aliases of play fg where set)

## Setup flow (`src/styles/layout.css`, `.setup-wrap`)

- `--setup-border`, `--setup-surface`, `--setup-muted`

## Accuracy UI theme (`src/styles/layout.css`)

`body[data-ui-theme="accuracy"]` overrides:

- `--color-bg`, `--border-default`

## Home shelf (`src/home/home.css`)

- `--et-shelf-h` (two breakpoints)

## Settings → Advanced embed (`src/components/nav/forge.css`, `.app-shell--setup .et-settings-advanced`)

Re-declares `--term-*` and `--play-*` aliases so Advanced panel matches play styling inside setup.

## Import order

Tailwind runs from `src/index.css`. Shared sheets load in `src/main.jsx` (tokens → … → components → `index.css`). Screen CSS loads from the component that owns the screen (`home.css`, `chat.css`, `forge.css`, `studio.css`).

## PurgeCSS (unused-selector report)

1. Run **`npm run css:purge-report`** — writes **`.purgecss-report/`** (gitignored): purged copies of each `src/**/*.css` file, **`SUMMARY.json`** (rejected selector counts per file), and **`*.rejected.txt`** / **`*.rejected.css`** only when something was dropped.
2. If real classes are listed as rejected, extend **`purgecss.config.cjs`** (`safelist.standard`, `safelist.greedy`, or `safelist.deep` for `data-*`).
3. Only remove rules from **`src/`** after you are sure they are unused (JSX/string extractors miss template-built class names unless safelisted).
4. **`npm run css:lint`** should stay clean after edits.
