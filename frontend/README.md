# ElephantTavern Frontend

This is the React web interface for ElephantTavern play sessions.

## For players

- **Playing a session:** Start the app via `npm start` from the root directory, then open `http://localhost:5173`.
- **Troubleshooting:** See [USER_GUIDE.md](../docs/USER_GUIDE.md) for session controls, slash commands, and UI features.

## For developers

- **Running the dev server:** `npm run dev` (then `npm run start` from the root workspace wraps both API and frontend).
- **Building for production:** `npm run build` (output in `dist/`).
- **Code style:** See [CSS_CONVENTIONS.md](./docs/CSS_CONVENTIONS.md) for styling guidelines.

## Architecture

The frontend is a React SPA that communicates with the API backend (`api/`):

- **Components** organize UI sections (play, studio, home).
- **Hooks** manage session state, chat, and preferences.
- **CSS modules** co-locate styles with components; tokens in `src/styles/tokens.css`.

### Key directories

```
src/
  components/      # React components (play, studio, UI)
  hooks/           # Custom hooks (useChatState, usePlay)
  home/            # Home screen
  studio/          # World authoring UI
  styles/          # Global tokens and layout
  utils/           # Utility functions
  App.jsx          # Root component
  index.css        # Base styles
```

**Rapid references:**
- **Slash command UI:** `src/constants/slashCommands.js`
- **Chat state & turn submission:** `src/hooks/useChatState.jsx`
- **Play context:** `src/context/PlayProvider.jsx`

---

Detailed docs: [DATA_GUIDE.md](../docs/DATA_GUIDE.md), [AUTHORING_GUIDE.md](../docs/AUTHORING_GUIDE.md).
