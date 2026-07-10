# ElephantTavern — User Guide

> **What this is:** A self-hosted AI roleplay *simulation engine*. Not a chat wrapper. The LLM writes the story; the database holds the truth.

---

## Table of Contents

1. [Quick Start](#1-quick-start)
2. [Modes of Play](#2-modes-of-play)
3. [The Play Screen](#3-the-play-screen)
4. [Commands](#4-commands)
5. [Combat and Techniques](#5-combat-and-techniques)
6. [Inventory](#6-inventory)
7. [Character DM Mode](#7-character-dm-mode)
8. [Sessions and Saves](#8-sessions-and-saves)
9. [Token Economy Presets](#9-token-economy-presets)
10. [Music Moods](#10-music-moods)
11. [Feedback System](#11-feedback-system)
12. [Troubleshooting](#12-troubleshooting)

---

## 1. Quick Start

1. **Install and run** (see `README.md`). The backend starts on `http://localhost:8000`; the frontend on `http://localhost:5173`.
2. Open the browser to the frontend URL.
3. **Casual (default):** On Home, **paste a SillyTavern PNG/JSON card** or describe a character — one click to chat. Memory, NCE lore, and state tracking run in the background; you do not configure them.
4. **Try demo:** Fresh installs show **Ashfall Crossing** with a **Try demo** badge. Click the world card (or **Play**) to launch instantly as **Jordan Reed** — no Studio persona required first.
5. **World play:** Pick any world from the shelf. **Play** launches Casual mode in one click (last persona, sole library persona, or demo default). **Customize** opens the deploy panel — choose **Your persona** or **World character** to play as a cast NPC (they are removed from the NPC list). **Continue** resumes a saved session for that world.
6. Type your action in the input box and press **Enter**.

Casual is the flagship experience: streamed narration, parallel referee/intent when needed, and analyst state updates after each turn (HP, inventory, relationships sync within seconds — no extra message required). **Simulation** in the Deployment panel is for authors who want the full systems grid and optional semantic referenced entities.

**Deployment shortcuts (Casual):** World cards use **Quick Play** by default. The Customize wizard skips the mechanics step (systems are on). **Play now** on step 1 and **Talk now** in Character DM skip straight to chat. If you have no library persona yet, you can create one inline on the deploy screen.

---

## 2. Modes of Play

### Casual (default — flagship)
Fast, low-friction play with full depth: episodic memory recall, NCE lore (including intent prefetch), lexical referenced-entity blurbs, inventory/techniques, and background analyst. Semantic Lane R stays off on the hot path for speed. A one-line status strip above the input shows recalls and lore loads; vitals update after the analyst finishes.

### Simulation (author lab)
Same engine, but Deployment exposes every systems toggle plus optional **semantic referenced entities** (warm the cache first — cold cache can add many seconds to prompt build). Use token economy presets in the Sampling wing when tuning cost.

### World Play
Full-featured world sessions: combat math, technique gating, hard rules enforcement, the Analyst writing to the shared knowledge graph, NPC intent planning, and session memory.

### Character DM Mode
One-on-one conversation with a single character in an isolated sandbox. Mechanics are off; lore accumulates per-chat. Select a character card from the Studio and open it in DM mode.

Key difference: analyst extractions stay inside the sandbox — they do not touch the shared world database.

### Standalone Mode
No world loaded. Scene, characters, and rules are provided entirely by the session init. Used for testing or custom one-offs.

---

## 3. The Play Screen

| Element | What it shows |
|---------|--------------|
| **Narration panels** | The narrator's output, broken into scene / dialogue / action panels |
| **Vitals bar** | HP, energy (CE), and conditions for all characters in the scene |
| **Turn counter** | Turns elapsed this session |
| **Music mood** | The tag the narrator set in `<music_mood>` — `downtime`, `combat`, `social`, etc. |
| **Turn status strip** | Lightweight line above input: memories recalled, NCE lore loaded, world state updated |
| **Diagnostics panel** | All LLM calls, token counts, extraction results (click to expand) |
| **Analyst log** | What the Analyst wrote to the database this turn |
| **Event log** | Raw event timeline (technique uses, combat impacts, scene shifts) |
| **Sampling wing** (wrench icon) | Temperature sliders, **stream narration** toggle, active model routes |

**Streaming:** Open the right **Sampling** drawer and enable **Stream narration as it generates** to see prose during the narrator call (**default: on**). If streaming fails for your provider, the turn still completes normally.

**Response time:** Before narration, only **referee** (when rules exist) and **intent** (when NPCs are in scene) may run — **in parallel** when both apply. The **analyst** (state extraction) runs in the **background** after narration is shown. Open the **Diagnostics** wing (lightbulb) and check `stage_timing_ms` — **prompt build** breaks down RAG/NCE vs referenced-entities vs memory. If **prompt assembly** is slow, check whether **semantic referenced entities** is on (Deployment panel); it can trigger hundreds of embedding API calls on cold cache.

---

## 4. Commands

Type `/` at the start of your message to issue a system command. Commands **do not** consume a narration turn.

| Command | Effect |
|---------|--------|
| `/damage <character> <amount>` | Subtract HP |
| `/heal <character> <amount>` | Restore HP |
| `/spawn <character_id>` | Add a character to the scene |
| `/condition <character> <condition>` | Apply a condition string |
| `/dead <character>` | Mark character as dead (removed from universe) |
| `/good` | Record a positive feedback note on the last narration |
| `/bad <optional note>` | Record a negative feedback note; note is used to steer future turns |
| `/save` | Force-save the current session |
| `/pin <text>` | Pin a note to every prompt for the rest of the session |
| `/unpin <text>` | Remove a pinned note |

---

## 5. Combat and Techniques

Combat is triggered when your message includes a known technique name or a combat keyword ("attack", "strike", "blast", etc.).

**Before narration, the engine:**
1. Checks that your character has the technique (base or unlocked).
2. Checks cooldowns.
3. Checks that your character is not stunned / incapacitated.
4. Deducts energy cost.
5. Sets cooldown turns.

If any check fails, you receive an `ACCESS DENIED` error before a turn is consumed.

**Techniques are defined per world in `techniques.json`.** The referee also validates your move against active hard rules before narration.

**NPC combat:** NPCs also have their technique energy deducted by the intent stage — but only if their character card has a `state.stats.energy` field. Cards without stats skip energy deduction silently.

---

## 6. Inventory

Items are tracked per character in their `state.inventory` list. The narrator respects the **Gear Lock rule**: it may only use props listed in the character's **Inventory** and **Appearance**. Invented items are a bug to report.

Add items with `/spawn item:<item_id>` or by authoring the character's starting inventory in the Studio. Remove items with `/damage item:<item_id> 0` (or the analyst will handle item loss on significant in-story events).

---

## 7. Character DM Mode

1. Go to the **Studio → Characters** and open a character card.
2. Click **Open DM Chat**.
3. A private sandbox world is created (named `dm_<id>`). The character's lore fields are copied; techniques and stats are stripped.
4. Play as normal. Milestones and relations the analyst extracts are written to the sandbox's `world.json` and become lore for future turns.
5. The sandbox is deleted when you delete the save.

**Important:** DM mode is prose-first. Combat mechanics and hard rules are disabled. The narrator follows the character's voice and psychology rather than world rules.

---

## 8. Sessions and Saves

Sessions are stored in SQLite (`saves/engine.db`) and the `saves/` folder (JSON metadata).

- **Auto-save:** Every turn the session context is updated in memory. Explicit `/save` writes it to disk.
- **Load:** From the Home screen, click an existing session card.
- **Export:** From the session header → Export. Produces a portable JSON bundle.
- **Import:** Home → Import Session.
- **Rename:** Click the session title to edit it inline.

> **Note:** Session memory (episodic events, entity attributes) is stored in `engine.db`. If you delete `engine.db`, all entity history is lost but session text is preserved in the JSON saves.

---

## 9. Token Economy Presets

Token economy controls how much context is sent to the LLM per turn. Available presets:

| Preset | Best for |
|--------|---------|
| `off` (default) | Best quality; sends full context |
| `moderate` | Groq free tier; respects RPM/TPM limits |
| `aggressive` | Very tight API limits; skips validation LLM, trims history to 2 turns |

Set the preset on session init from the **Advanced** section, or configure a world-level default in `config.json → system_runtime.token_economy`.

---

## 10. Music Moods

The narrator emits a `<music_mood>` tag each turn. The frontend uses this to signal what kind of scene is happening. Values you may see:

- `downtime` — quiet, slice-of-life
- `combat` — active fighting
- `social` — dialogue-heavy
- `tense` — building conflict, no combat yet
- `resolution` — aftermath of combat or confrontation

The music mood has no mechanical effect; it is a signal for your own music player or ambiance system if you connect one.

---

## 11. Feedback System

After any turn you can type `/good` or `/bad [note]`. The engine stores your feedback linked to the world:

- **Good feedback** causes the engine to show snippets of liked narration in future turns as style anchors ("PLAYER-LIKED SNIPPETS").
- **Bad feedback** with a note causes the engine to display the note as a warning ("PLAYER-DISLIKED PATTERNS") to steer the model away.

Feedback is per-world and accumulates across sessions.

---

## 12. Troubleshooting

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| "ACCESS DENIED — technique on cooldown" | Your cooldown hasn't expired | Wait the stated number of turns |
| Narration doesn't mention an item you have | Item not in `state.inventory` | Use Studio to add it |
| NPC keeps repeating the same action | History loop in intent prompt | Use `/bad loop` to flag it |
| "No narration block returned." | Model returned malformed XML | Try again; if persistent, switch model |
| Session memory seems to forget past events | FTS index may be inconsistent | Stop server, run `python -m engine.memory_store rebuild_fts`, restart |
| Analyst extractions show `firewalled` | DM firewall blocked an entity name | Expected behavior in Character DM mode |
| Model returns garbage in streaming mode | Provider streaming misconfiguration | Try again; switch narrator provider or disable stream fallback in dev tools |

---

*For technical details see [TECHNICAL_GUIDE.md](./TECHNICAL_GUIDE.md). For world and character authoring see [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md).*
