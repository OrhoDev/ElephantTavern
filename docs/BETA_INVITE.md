# ElephantTavern - beta invite kit

Use these templates for closed beta outreach. Tweak tone for your audience; keep the ask consistent.

---

## Short Discord post

```
🐘 **ElephantTavern** - looking for beta testers

RP engine where **state lives in Python**, not in the model. HP, inventory, techniques, and rules are database rows the narrator can't rewrite.

**Fastest path:** import a SillyTavern PNG/JSON → one-on-one character chat. No world setup.

**Also:** deploy a world pack for mechanics-heavy scenes (JJK-style techniques, inventory, analyst logs).

Stack: local-first, FastAPI + React, Groq or Ollama. Windows / macOS / Linux.

**Want in?** Reply with:
1. What you usually play (ST cards, original worlds, solo, group)
2. Your LLM setup (Groq key, local Ollama, both)
3. One thing you'd want this to do better than SillyTavern

Known gaps: Windows/macOS installers are available on GitHub Releases (see `docs/INSTALLER.md`); unsigned builds may need SmartScreen/Gatekeeper bypass. Extensions/plugins not supported pre-launch. MIT licensed.

Docs: see `docs/USER_GUIDE.md` in the repo.
```

---

## Reddit post (r/SillyTavern or r/LocalLLaMA)

**Title:** `[Beta] ElephantTavern - deterministic RP state + SillyTavern card import (local/Groq)`

**Body:**

```
I'm building **ElephantTavern**, a narration engine where simulation state is authoritative - HP, inventory, techniques, and world rules live in structured data and SQLite, not in whatever the LLM remembers this turn.

**Why it might interest ST users**
- Import SillyTavern character cards (PNG/JSON) and start a private one-on-one chat immediately
- Optional world packs when you want mechanics: techniques with permission gating, inventory, analyst/referee pipeline, searchable turn history

**Why it might interest LocalLLaMA users**
- Route cheap tasks to small models; save the big model for narration
- Runs fully local with Ollama, or hybrid with Groq
- Inspectable prompts via the Systems / diagnostics drawer

**Quick start**
1. Prefer **GitHub Releases** installer (Windows Setup.exe / macOS .dmg) — see `docs/INSTALLER.md`
2. Or clone: `pip install -r requirements.txt`, `npm run setup`, `.env`, `npm start`
3. Browser → import a card or describe a character

**Looking for ~10 beta testers** who will:
- Try the card-import path first (happy path)
- Report one bug or UX friction with steps to reproduce
- Optionally try a world deploy and note what felt confusing

**Not in scope for beta:** plugin API, marketplace, mobile app.

Reply or DM if you want access. Happy to walk through setup on Discord.
```

---

## What to ask beta testers

| Ask | Why |
|-----|-----|
| Did card import work on your file? (PNG vs JSON) | Core wedge |
| Time from `npm start` to first reply | Setup friction |
| Did HP/inventory/rules behave as expected in a world session? | Engine trust |
| What broke or felt slow? (with screenshot / analyst log) | Actionable bugs |
| Would you recommend it to an ST friend? Why or why not? | Positioning signal |

**Optional survey (Google Form / Discord thread):**

1. Which path did you try first? (Card import / Describe / World deploy)
2. LLM provider used (Groq / Ollama / other)
3. Biggest confusion (1 sentence)
4. One feature you expected but didn't find
5. NPS 0–10

---

## Known limitations (be upfront)

- **Setup:** Windows/macOS installers on GitHub Releases (`docs/INSTALLER.md`); unsigned builds may trip SmartScreen/Gatekeeper. Contributors can still use `python` + `npm start`.
- **Name / repo:** product is **ElephantTavern**; GitHub repo may still be `OrhoRPEngine`.
- **Extensions:** no plugin system before public launch; extensibility is world packs + card import.
- **Bundled content:** sample worlds ship with the repo; quality varies - testers should try import path first.
- **API keys:** Groq free tier works for testing; local Ollama avoids cloud keys but needs disk/RAM.
- **Multiplayer:** single-player sessions only.
- **Mobile:** desktop browser only for now.

---

## Follow-up message (after they try it)

```
Thanks for testing ElephantTavern!

If anything felt broken:
1. What were you trying to do?
2. Card import or world play?
3. Screenshot of the error or Analyst log snippet

If it worked: what would make you open it again tomorrow?
```
