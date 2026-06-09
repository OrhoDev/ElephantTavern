# ElephantTavern

> **The AI roleplay engine that actually remembers.**
> Rules in Python. Story in the model.

Every other AI roleplay tool has the same problem: the AI is responsible for remembering your world. It forgets. It contradicts itself. Three sessions in, your character has gold they spent two sessions ago and a sword they dropped an hour ago.

ElephantTavern solves this by taking memory away from the AI entirely. Your HP is a database row. Your inventory is a database row. Your techniques, your relationships, your world state — all database rows. The AI doesn't decide what's true. It's told what's true, and it narrates around it.

**What that means in practice:**
- The AI cannot hallucinate your inventory — it receives a list of what you actually carry
- The AI cannot forget your HP — it's injected from SQLite before every response
- The AI cannot grant you a technique you don't have — permissions are gated in code, not prose
- The AI cannot drift on world rules — your rules are enforced by a Referee before narration

If SillyTavern is a powerful chat frontend for LLMs, ElephantTavern is a simulation engine that uses an LLM as its narrator.

**Authoring worlds and cast?** See **[DATA_GUIDE.md](./DATA_GUIDE.md)** — what to put in each field, Studio vs JSON, and token discipline.

---

## Is this for you?

**ElephantTavern is for you if:**
- You run long campaigns and hate when the AI forgets established facts
- You want HP, energy, abilities, and inventory tracked reliably
- You're building a world with real mechanics — costs, cooldowns, permissions
- You want to inspect exactly what the AI was told on any given turn
- You're a SillyTavern user who wants deterministic state on top of good narration

**ElephantTavern is probably not for you if:**
- You want image generation, TTS, or a large extension ecosystem (use SillyTavern)
- You want instant setup with no configuration (use Character.AI)
- You need mobile-first design
- You want a massive public character library to browse

**Compared to SillyTavern:**

| | SillyTavern | ElephantTavern |
|---|---|---|
| Core idea | Universal chat frontend | Simulation engine + narrator |
| Memory | RAG over text (probabilistic) | SQLite rows (deterministic) |
| HP / stats | Prose or extensions | Built-in, enforced in code |
| Techniques / abilities | Prompt text in card | Gated library with BM25 retrieval |
| Items / inventory | Freeform text | Typed library + runtime tracking |
| World building | Lorebooks, World Info | Worlds with config, lore, schema |
| Import | Native card format | Imports SillyTavern PNG/JSON cards |
| Extensions | Hundreds | Not applicable |
| Setup time | 20-40 min for new users | Under 5 min |

---

## Table of contents

1. [Requirements & installation](#1-requirements--installation)
2. [First run](#2-first-run)
3. [Core concepts (read this first)](#3-core-concepts-read-this-first)
4. [Home screen](#4-home-screen)
5. [Starting a session](#5-starting-a-session)
6. [The play screen](#6-the-play-screen)
7. [Slash commands](#7-slash-commands)
8. [Sessions: save, load, export](#8-sessions-save-load-export)
9. [Settings & models](#9-settings--models)
10. [Studio — overview](#10-studio--overview)
11. [Studio — characters](#11-studio--characters)
12. [Studio — personas](#12-studio--personas)
13. [Studio — worlds](#13-studio--worlds)
14. [Studio — techniques](#14-studio--techniques)
15. [Studio — items](#15-studio--items)
16. [Studio — music tracks](#16-studio--music-tracks)
17. [Importing SillyTavern cards](#17-importing-sillytavern-cards)
18. [Hard rules](#18-hard-rules)
19. [How a turn works](#19-how-a-turn-works)
20. [Files on disk](#20-files-on-disk)
21. [Power user: world config.json](#21-power-user-world-configjson)
22. [Troubleshooting](#22-troubleshooting)
23. [Glossary](#23-glossary)

---

## 1. Requirements & installation

### What you need

- **Python 3.10+**
- **Node.js 18+**
- **At least one LLM provider:**
  - **Groq** (recommended — free tier, fast) — [console.groq.com](https://console.groq.com)
  - Or OpenAI, Anthropic, or Ollama (local)
- Optional: **Ollama** for local inference and/or embeddings

### Install

```bash
# Clone the repo, then:
python -m venv .venv

# Activate (Windows PowerShell):
.\.venv\Scripts\Activate.ps1

# Activate (macOS / Linux):
source .venv/bin/activate

pip install -r requirements.txt
npm run setup
```

Copy `.env.example` to `.env` and add your key:

```env
# Get a free Groq key at console.groq.com
GROQ_API_KEY=your_key_here

# Optional:
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
OLLAMA_BASE_URL=http://localhost:11434
```

### Run

```bash
npm start
```

Opens:
- Backend API: `http://127.0.0.1:8000`
- Frontend: Vite dev server (check terminal for port, usually `5173`)

Open the frontend URL in your browser.

---

## 2. First run

### Step 1 — Connect a model

The first time you open the app, you'll see a **"Before you begin"** screen. This won't go away until a working model is configured.

**Recommended path:** Use Groq. It has a free tier, is fast, and takes one minute to set up.

1. Go to [console.groq.com](https://console.groq.com) and create a free account
2. Create an API key
3. Paste it into the Groq field on the Before You Begin screen
4. Click **Test connection** — you should see a green checkmark
5. Click **Continue**

Alternatively, if you have Ollama running locally, enter your Ollama URL and click Test.

### Step 2 — Create your first content

You'll land on the **Home screen**. If it's empty, you'll see prompts to create your first character or world. Click one — it takes you to **Studio**, the authoring environment.

**Fastest path to playing:**
- Click **+ Character** (Home empty row or nav **Forge → Character**), fill in a name and a short personality, click **Save**
- Go back to Home, click the character card, walk through the **3-step chat wizard** (optional Persona → Mechanics → Scene), click **Start session**
- Start talking — use `"quotes"` for speech and `*asterisks*` for actions (see [Typing and sending](#typing-and-sending))

**For a full world experience:**
- Click **+ World**, enter a name and a short world description, click **Create**
- In Studio, add characters to the world
- Go to Home, click the world card, configure the deployment, click **Launch**

### Step 3 — Play

Type in the chat box. Press Enter to send. The engine processes your message, updates state, and narrates the response.

If something doesn't work, check the [Troubleshooting](#22-troubleshooting) section.

---

## 3. Core concepts (read this first)

These terms appear throughout the app and this guide. Understanding them upfront will save confusion.

### Character vs Persona

**Character** — A fully defined entity with stats, techniques, inventory, and world context. Characters belong to worlds (or the global library). Use a Character when you're playing as a defined role within a specific world.

**Persona** — A portable "you" identity that travels across worlds. No world-specific mechanics attached. Use a Persona when you want the same player identity in multiple different worlds without world baggage carrying over.

*When in doubt: if you're playing a specific character in a specific world (e.g., "I'm a detective in 1940s noir"), use a Character. If you want a persistent self across multiple worlds, use a Persona.*

### Library vs World

**Library** — The global collection of characters, techniques, items, and tracks. Think of it as your asset storage.

**World** — A specific simulation environment. Worlds pull from the library (link characters, techniques, items) and can override them locally.

A character can exist in the library and be linked to multiple worlds, with different stats in each.

### Techniques

Abilities a character can use. Defined in the global **Technique Library** with names, descriptions, costs, and tags. Characters are given a list of permitted techniques. During play, only permitted techniques are retrieved into the prompt — the AI cannot narrate a technique the character doesn't have.

### Items

Physical objects with defined properties (slot, effects, AI hint). Tracked in the **Item Library**. Characters have loadouts (starting inventory). Items gained or lost during play are tracked in the session database — not in the AI's memory.

### Hard Rules

Short declarative constraints that are always enforced. Examples: "Magic does not exist in this world" or "Choso never mentions his brothers unless the player brings it up." Applied at world level (absolute ceiling) and character level. Checked by the Referee before every narration.

### The Referee

A fast, cheap LLM call that runs before the main narration. It checks: is what the player is trying to do valid? Does it violate any hard rules? Does it require a technique the character doesn't have? If it fails, narration is blocked and the user is told why.

### Session

A single run of the simulation. Has its own history, state snapshot, and memory. Sessions are saved automatically to SQLite. You can resume, export, or search past sessions from Home.

### Diagnostics

Every turn, ElephantTavern records exactly what it injected into the AI's prompt — which techniques were retrieved, what state was included, what the Referee decided. This is visible in the **Diagnostics drawer** during play. If something goes wrong, this is where you find out why.

---

## 4. Home screen

Your launch pad.

- **Latest chat** — Resume your most recent session instantly
- **Recent chats** — Your last few sessions across all worlds and characters
- **Worlds** — Every world you've created. Click to open the deployment panel.
- **Characters** — Library and world-linked cast (grouped by world). Click a card to open the character-DM wizard or edit in Studio.
- **Forge menu** (nav bar) — Quick create: Character, Persona, World, Technique, Track (items are Studio-only)

### Empty state

If you have no saved chats yet, Home shows a **welcome panel** (even when bundled worlds exist): import a SillyTavern card or describe a character to jump into a one-on-one chat. Full world deploy lives under **Worlds**, labeled **Advanced** in that mode.

---

## 5. Starting a session

### Character DM (one-on-one chat)

Click a character card on Home → **3-step wizard** (your name / persona → Mechanics toggles → opening scene) → **Start session**. A player name is required — it powers `{{user}}` tokens and your turn label. You're talking directly to that character: no world stat crunch by default (inventory, techniques, NPC intent, and rules validation are off unless you override them in the wizard).

Each new chat provisions a private `dm_*` sandbox on disk. Lore, milestones, and relationship beats from the Analyst can accumulate inside that chat — they do not bleed into other chats with the same character or into the authored source world. Start another chat for a clean slate.

When you branch a character DM, the branch copies the parent sandbox at the fork so timelines diverge without sharing further writes.

### World session — Deployment panel

Click a world card on Home to open the **Deployment panel**.

| Field | What it does |
|-------|-------------|
| **You play as** | Which character is the player character |
| **In scene** | Which NPCs are present at the start (click to toggle) |
| **Persona** | Optional — overlay a Persona identity on your PC |
| **Scene** | Starting location and situation text |
| **Chapter label** | Optional story chapter name |
| **Session name** | Label for your saves list |

**Advanced options:**

| Option | What it means |
|--------|--------------|
| **Inference** | Cloud (Groq/API) or local (Ollama) for narration |
| **Font** | Themed (world-specific) or Neutral (clean) |
| **Token budget** | Off = full quality. Moderate = slightly compressed. Aggressive = maximum compression, good for free API limits. See [token budget](#token-budget) for tradeoffs. |
| **RP style** | Balanced works for most. Tactical emphasizes mechanics and inventory. Romance softens combat emphasis. Slice of life de-emphasizes stats entirely. |
| **Inventory system** | Whether item details appear in the narrator's context each turn |

Click **Launch** when ready.

---

## 6. The play screen

### Layout

The play screen has three zones:

```
┌─────────────┬──────────────────────────┬─────────────┐
│  LEFT RAIL  │         CENTER           │  RIGHT RAIL │
│  (Story)    │      (Narrative)         │  (Engine)   │
└─────────────┴──────────────────────────┴─────────────┘
```

**Center** — The narrative. This is where the story appears and where you type. Nothing else lives here.

**Left rail — Story drawers:**

| Icon | Drawer | What's inside |
|------|--------|---------------|
| People | **Scene** | Active NPCs, scene name, turn count |
| Palette | **Customization** | Scene text, world clock, narration length, HP/energy bar colors, weather |
| Books | **Lore** | Searchable people entries and world setting chunks |
| Gavel | **Hard rules** | All active rules for this session |

**Right rail — Engine drawers:**

| Icon | Drawer | What's inside |
|------|--------|---------------|
| Info | **Vitals** | Your HP, energy, inventory, cooldowns, world clock |
| History | **History** | Save list, transcript search, export |
| Wrench | **Sampling** | Temperature and top-p (generation controls) |
| Lightbulb | **Diagnostics** | What was injected last turn, analyst log, rule snippet |
| Plus | **New chat** | Return to setup / start a new run |

### Typing and sending

**Message markup** (standard RP convention — the engine teaches this to the narrator every turn):

| Markup | Meaning |
|--------|---------|
| `"quoted text"` | Spoken dialogue |
| `*asterisk prose*` | Action, gesture, or description (not spoken aloud) |
| Plain text | Scene description or narration |
| `**double asterisks**` | Impact / emphasis beat (optional) |
| `'single quotes'` | Internal thought (display only) |
| `//` prefix | OOC note or description |

Do not wrap an entire mixed line in outer quotes. No required order — use quotes and asterisks however fits.

- **Normal text** → full turn pipeline (validation → NPC decisions → narration)
- **`/command`** → slash command, processed in Python, most skip the LLM entirely
- **Shift+Enter** → newline without sending

### The HUD

Your Vitals drawer shows:
- **HP and energy meters** — live values from the database, not AI memory
- **Cooldowns** — technique cooldown counts in turns
- **Inventory** — item tiles; hover for details

In **Settings → Advanced**, enable **God mode** to click any stat and edit it directly. Changes take effect on the next turn.

### After a narration

- **`/good`** — Save this style of narration as a preference for this world
- **`/bad`** — Save this as something to avoid
- **Regenerate** — Get a different narration without advancing simulation state

### Diagnostics — what to look for

If something goes wrong (AI ignores a technique, gives you an item you shouldn't have, breaks a rule):

1. Open the **Diagnostics drawer** (lightbulb icon, right rail)
2. Look at **what was injected** — did the technique appear in the retrieved list?
3. Look at **Referee result** — did validation pass or get skipped?
4. Look at **Analyst log** — did the last turn's state extraction catch what changed?

If a technique isn't appearing: check that it's linked to both the world AND the character's `base_techniques` list in Studio.

---

## 7. Slash commands

Commands are typed directly in the chat input. They're processed by Python — most don't spend any narrator tokens.

### Combat & characters

| Command | Example | What it does |
|---------|---------|-------------|
| `/damage` | `/damage 25 "Gojo"` | Subtract HP; marks defeated at 0 |
| `/heal` | `/heal 10 "Yuji"` | Restore HP up to max |
| `/spawn` | `/spawn "Megumi"` | Add character to active scene |
| `/remove` | `/remove "Megumi"` | Remove from active scene |
| `/dead` | `/dead "Curse"` | Defeat and remove; records death |
| `/condition` | `/condition "Stun" 3 "Yuji"` | Apply timed status effect (N turns) |

### Inventory

| Command | Example | What it does |
|---------|---------|-------------|
| `/give` | `/give "Yuji" "Cursed Tool"` | Add item to character (resolves item library) |
| `/take` | `/take "Yuji" tool_name` | Remove item from character |
| `/inv` | `/inv` | List all scene character inventories |
| `/ginv` | `/ginv` | List the global shared stash |
| `/gadd` | `/gadd "Healing Potion"` | Add item to global stash |
| `/guse` | `/guse "Healing Potion"` | Consume one from global stash |

### Time & scene

| Command | Example | What it does |
|---------|---------|-------------|
| `/time` | `/time 14:30` or `/time 870` | Set world clock (time or minutes from midnight) |
| `/day` | `/day 3` | Set in-world day number |
| `/weekday` | `/weekday fri` | Set weekday anchor |
| `/weather` | `/weather overcast` | Set session weather string |
| `/location` | `/location Shibuya` | Set scene location text |
| `/chapter` | `/chapter 20` | Set turns per chapter (pacing) |

### Meta

| Command | What it does |
|---------|-------------|
| `/good` | Like the last narration (saves as world preference) |
| `/bad` | Dislike the last narration (saves as world preference) |

**Tip:** Commands are case-insensitive. Character names are matched loosely — `"yuji"` will find `"Yuji Itadori"` if unambiguous.

---

## 8. Sessions: save, load, export

- **Autosave** — Every turn is saved to SQLite automatically. You won't lose progress.
- **Resume** — From Home, click any session in Recent Chats to resume exactly where you left off.
- **Rename / delete** — Right-click or use the menu on session cards on Home.
- **Export** — Full session JSON from History drawer → Export. Backs up history, state, characters in play, and preferences.
- **Import** — Restore from a session JSON export.
- **Park** — Suspends an active session so you can start another without losing state.

---

## 9. Settings & models

Open **Settings** from the nav bar (gear icon).

### API Keys tab

Configure your provider keys here. Keys are stored in your `.env` file — never in the database, never sent anywhere except directly to the provider.

Each provider has a **Test** button that makes a minimal API call to verify the key works.

**Recommended setup for new users:** Configure Groq (free tier) for everything. Switch specific tasks to other providers later if you want higher quality narration or local inference.

### Models & Cost tab

ElephantTavern routes different tasks to different models. This is how it stays cheap — only narration needs a powerful model. Everything else (classification, extraction, validation) runs on small fast models.

**Tasks and what they do:**

| Task | What it is | Recommended tier |
|------|-----------|-----------------|
| **Narrator** | Main story writing | Best model you have |
| **Referee** | Rule and validity checking | Small/cheap/local |
| **Analyst** | Extracting state changes from prose | Small/cheap/local |
| **Classifier** | Deciding if a message changes state | Smallest/fastest |
| **Intent (NPC)** | NPC decision making | Small/cheap/local |
| **Summarizer** | Session chronicles and memos | Small/cheap |
| **Architect** | Seed-to-character/world extraction | Small/cheap |
| **Embedder** | Vector embeddings (semantic memory) | Local only (Ollama) |

Each task has a **fallback chain** — if the primary model fails or is unavailable, it tries the next in the list. Configure this by clicking any task row.

**Cost estimate** — The panel shows an estimated cost per turn based on your current configuration. This updates live as you change model assignments.

### Token budget

Controls how much context is sent to the AI each turn.

| Setting | What changes | When to use |
|---------|-------------|-------------|
| **Off** | Nothing — full context | Paid API with budget |
| **Moderate** | Shorter history, smaller memory retrieval | Free tier or large worlds |
| **Aggressive** | Maximum compression; may skip Referee LLM call | Very tight API limits |

**What you lose on Aggressive:** The Referee may be skipped (hard rules still apply via code, but the LLM validation step is bypassed). Memory retrieval returns fewer results. Technique descriptions are truncated.

### Advanced tab

- **Direct stat edit (God mode)** — Click HP/energy values in the Vitals drawer to edit them directly
- **Smart BGM** — Automatic background music based on scene context
- **Systems / diagnostics** — Per-turn pipeline visibility panels
- **Session utilities** — Export, new simulation, clear session

---

## 10. Studio — overview

**Studio** is where you build your content. Access it from the nav bar (brush icon) or from any "Edit in Studio" link.

Sidebar sections:

| Section | What you build here |
|---------|-------------------|
| **CHARACTERS** | Player characters, NPCs, personas |
| **WORLDS** | World configs, lore, schemas |
| **TECHNIQUES** | The global ability library |
| **ITEMS** | The global item library |
| **TRACKS** | Background music |

**Quick create chips** at the top: Character, Persona, World, Technique, Item, Track.

**Unsaved changes** — If you navigate away with unsaved edits, a prompt asks whether to save or discard. This won't silently lose your work.

**Analyst assist** — Most forms have an **Analyst** button that uses AI to fill in fields from a short description. Useful for quickly populating personality, background, and technique descriptions.

---

## 11. Studio — characters

### Creating a character

1. Click **Character** chip (top of Studio), or use **Forge → Character**
2. Optional: paste a **narrative seed** in the left column and click **Run Analyst** to fill fields
3. Fill in the form (or edit via **YAML** toggle for bulk paste):

| Field | What to put here |
|-------|-----------------|
| **Name** | Character's name |
| **Personality** | Core traits, 2-4 sentences. This is injected every turn. |
| **Speaking style** | How they talk — tone, vocabulary, cadence |
| **Background** | Physical description and backstory. Less frequently injected. |
| **First message** | Character DM opening line — mixed prose, `*actions*`, and `"quoted speech"`; do not wrap the whole message in quotes |
| **Example dialogue** | Sample exchanges to anchor voice consistency (`{{char}}` / `{{user}}` tokens ok) |

4. Upload a **portrait** (optional but helps identification in scene)
5. If assigning to a world with mechanics enabled, fill in **World fields** (custom schema)
6. Add **techniques** from the library (what abilities this character has)
7. Set **starting inventory** (items they carry at session start)
8. Add **relationships** (how they relate to other entities)
9. Add **character rules** (optional hard constraints on this character)
10. Click **Save** (toast confirms). Use **Chat with this character** on saved library characters to launch Character DM.

### Library vs world characters

Characters saved to the library are globally accessible. When linked to a world, they can have world-specific overrides (different stats, different techniques) without changing the base library record.

If you edit a character from within a world, you're editing the world override. The library copy is unchanged.

### Deleting characters

- **Remove from world** — Unlinks from world. Library copy remains.
- **Delete from library** — Permanently removes. Cannot be undone.

---

## 12. Studio — personas

A **Persona** is a portable player identity. It has personality and speaking style but no world mechanics (no techniques, no inventory, no world-specific stats).

Use a Persona when:
- You want the same "you" across multiple different worlds
- You don't want your player identity tied to one world's mechanics

Create via the **Persona** chip or **Forge → New persona**. Personas (player identity shells) appear in the Character DM wizard and world Deployment panel as optional “you” overlays — they are separate from NPC character cards on the Home **Characters** shelf.

---

## 13. Studio — worlds

### Creating a world

1. Click **World** chip
2. Enter a **slug** (short ID, e.g. `noir-detective`, `jjk`, `my-campaign`)
3. Enter a **display name** and optional lore seed
4. Toggle **Mechanics** (techniques, items, stat tracking) and **Lore** (NCE lore retrieval + character schema / world fields)
5. Click **Create**

This creates a folder at `worlds/<slug>/` with config and data files.

### Editing a world

**Cover image** — Shown on the Home screen world card. Upload via the image area.

**Lore sections** — Chunks of world lore. During play, relevant chunks are retrieved into the prompt using the NCE (Narrative Context Engine). Add as many as you need — only relevant ones are retrieved per turn.

**Intro message** — Text shown at the start of every new session in this world.

**Mechanics toggle** — When on, enables technique and item systems and stat tracking.

**Lore toggle** — When on, enables NCE/world lore retrieval and **character schema** (per-card setting identity: rank, clan, grade, etc.).

**Character schema** — Custom fields added to every character in this world. Examples: `curse_level` (number), `faction` (enum), `domain_expansion` (text). These appear in the character editor when the world is selected.

**Techniques** — Link techniques from the global library to this world. Only linked techniques are available in play.

**Items** — Link items from the global library. Only linked items resolve via `/give` and similar commands.

**Tracks** — Link background music tracks.

**World-local overrides** — You can override individual technique or item properties (description, cost, blurb) for this world without changing the global library definition.

### Deleting a world

Permanently removes the world folder. Characters in the library are not deleted — they just lose their link to this world.

---

## 14. Studio — techniques

Techniques are abilities characters can use. They live in the global library and are linked to worlds and characters.

### Creating a technique

| Field | Purpose |
|-------|---------|
| **Name** | Display name |
| **Description** | Mechanics text — what it does, cost, range, effects. This is what gets retrieved by BM25 into the prompt. Make it specific. |
| **Cost** | Energy/CE cost per use |
| **Requirements** | Prerequisites (level, condition, etc.) |
| **Tags** | Comma-separated tags for filtering |

### How techniques work in play

1. Technique is defined in the global library
2. Technique is linked to a world (`config.techniques`)
3. Technique is added to a character's `base_techniques` list
4. During play, only that character's permitted techniques are retrieved into the prompt
5. The AI can only narrate techniques that appear in the retrieved list
6. Costs and cooldowns are enforced by `system_math` in world config

**Sub-techniques** — Techniques can have a hierarchy using `Root:Sub` naming (e.g., `Domain Expansion:Infinite Void`).

### Deleting techniques

Blocked if still linked to a world or character. Use **Force delete** to remove all links first.

---

## 15. Studio — items

Items are physical objects tracked in the simulation.

### Fields

| Field | Purpose |
|-------|---------|
| **Name** | Display name |
| **Slot** | Category (weapon, consumable, armor, etc.) |
| **AI hint** | Short line injected when the item is carried. Keep this under 15 words — it appears every turn. |
| **Description** | Full description for Studio reference. Not injected every turn. |
| **Effects** | Mechanical notes |
| **Attributes** | Freeform key/value properties |
| **Tags** | For filtering |
| **Starting count** | Default quantity when assigned to a character |
| **Stackable** | Whether multiple copies merge into one stack |
| **Icon** | Image for the inventory HUD |

### AI hint vs description

The **AI hint** is what the AI sees every turn when the item is in a character's inventory. Keep it short and mechanical: `"Iron key — opens warehouse padlock"`. The full **description** is only for your reference in Studio.

---

## 16. Studio — music tracks

Upload MP3, WAV, OGG, or FLAC files. Add tags for filtering. Link tracks to worlds via `config.tracks`.

Legacy world-local tracks (in `worlds/<id>/tracks/`) are still served for existing worlds.

BGM can be manually selected from the Customization drawer during play, or set to **Smart BGM** (auto-selects based on scene context) in Settings → Advanced.

---

## 17. Importing SillyTavern cards

Studio → **Import character** button (or from the Home screen).

**PNG card** — Drag or select a SillyTavern character card PNG. The embedded character JSON is extracted automatically.

**Plaintext** — Paste any character description, bio, wiki text, or freeform writing. The **Analyst** (same extraction stack as Studio seed) fills structured fields from it.

After import, the character opens in the editor for review. Fields marked **review recommended** should be checked before use — AI extraction isn't perfect, especially for speaking style and first message.

**Portrait URLs** from SillyTavern cards may be external links that break over time. Re-upload the portrait locally in Studio.

---

## 18. Hard rules

Hard rules are short, declarative constraints that are always enforced. Unlike lore (which is retrieved and suggested), hard rules are checked by the Referee on every turn.

**Rule scopes:**

| Scope | Where to set it | What it covers |
|-------|----------------|----------------|
| **World** | Studio → World editor → World Rules | Absolute ceiling — applies to everything in this world |
| **Character** | Studio → Character editor → Rules | Applies to this character in any context |
| **Session** | Play → Hard Rules drawer | Applies only to the current session |

**Writing good rules:**
- Keep them short and declarative: "Magic does not exist" not "The world doesn't have magic because..."
- One rule per constraint — don't combine multiple constraints in one rule
- 300 character limit per rule

**When a rule is violated:** The Referee blocks the turn and tells the user which rule was violated and why. The user can rephrase and try again.

---

## 19. How a turn works

When you press Enter, this happens:

**1. Token budget applied**
The engine applies your budget settings — trims history to the configured window, caps memory retrieval, filters inactive character memos.

**2. State injection assembled**
Your character's current HP, energy, inventory, cooldowns, and status are read directly from SQLite and assembled into a structured block. This is not retrieved — it's a direct database read.

**3. Techniques retrieved (Lane M)**
BM25 search over the character's permitted techniques. Only techniques relevant to the current context are included. The AI cannot reference a technique that doesn't appear here.

**4. Lore retrieved (Lane A)**
If the world has NCE (Narrative Context Engine) enabled, relevant lore chunks are retrieved based on the current scene and message. World rules and setting details are surfaced here.

**5. Memory retrieved (Lane B)**
Hybrid search (BM25 + semantic) over the session event log. Relevant past events, relationship memos, and knowledge state are surfaced here.

**6. Referee runs**
A fast, cheap LLM call checks: Does this action violate any hard rules? Does it require a technique the character doesn't have? Is it physically impossible given current state? If it fails, narration is blocked.

**7. NPC intent generated**
A single structured decision pass plans what each active NPC wants to do this turn (with scene social map context). This happens before narration so NPCs act with agency, not just reactively.

**8. Narration**
The main LLM call. It receives all of the above as a structured prompt and writes the narrative response. It cannot contradict the injected state — the rules are already there.

**9. Analyst runs (post-turn)**
After narration, the Analyst reads the response and extracts state changes: "Kento's sword shattered" → `inventory.sword = broken`. These are written to SQLite for the next turn's injection.

**10. Autosave**
The full turn state is saved to SQLite.

### Token budget tradeoffs

| Budget | History | Memory retrieval | Referee | Technique text |
|--------|---------|-----------------|---------|---------------|
| Off | Full | Full | Always runs | Full |
| Moderate | 10 turns | Reduced | Always runs | Capped |
| Aggressive | 8 turns | Minimal | May be skipped | Minimal |

---

## 20. Files on disk

```
ElephantTavern/
├── api/                     # FastAPI backend (`api/__init__.py`)
├── engine/                  # Simulation kernel
├── frontend/                # React UI
├── library/
│   ├── characters.json      # Global character/persona library
│   ├── techniques.json      # Global technique library
│   ├── items.json           # Global item library
│   ├── tracks/              # Global BGM files + metadata.json
│   ├── portraits/           # Standalone character portraits
│   └── items/<id>/icon.*    # Item icons
├── worlds/
│   └── <world_id>/
│       ├── config.json      # World settings, linked IDs, system_math
│       ├── world.json       # Lore sections, intro_message
│       ├── characters.json  # World-linked characters (stubs or overrides)
│       ├── techniques.json  # Optional per-world technique overrides
│       ├── items.json       # Optional per-world item overrides
│       ├── portraits/       # World-specific portraits
│       ├── cover.*          # World cover image
│       └── nce_index.json   # Compiled lore index (auto-generated)
├── saves/                   # SQLite session files (gitignored)
├── .env                     # API keys (gitignored, never commit)
└── .env.example             # Template — safe to commit
```

**Your save files** are in `saves/`. Back this folder up if you want to preserve sessions.

**Never commit:** `node_modules/`, `frontend/dist/`, `.env`, `saves/`

---

## 21. Power user: world config.json

Hand-editing `worlds/<id>/config.json` gives you control over engine behavior. Use Studio for most edits; use this for bulk changes or features not yet in the UI.

Key sections:

| Key | What it controls |
|-----|-----------------|
| `world_name` | Display name |
| `system_directive` | Top-level narrator instruction (the law the AI must follow) |
| `narrator_style` | Tone and style instructions for the narrator |
| `forbidden_words` | Phrases the narrator must never use |
| `terminology` | Rename system labels (e.g., rename "Energy" to "Cursed Energy") |
| `system_math` | HP/energy names, tiers, per-technique costs, cooldowns, trait overrides |
| `mechanics` | Enable/disable the mechanics system |
| `lore` | Enable/disable the lore/NCE system |
| `character_schema` | Custom fields for all characters in this world |
| `techniques` | `["technique-id", ...]` — linked technique IDs |
| `items` | `["item-id", ...]` — linked item IDs |
| `tracks` | `["track-id", ...]` — linked track IDs |
| `rag` | Embedding retrieval settings |
| `nce` | NCE compile settings |
| `system_runtime` | Token economy default, compactor settings, post-narration checks |

After hand-editing, reload the session or start a new run. If Studio is open, changes may be marked dirty until reloaded.

---

## 22. Troubleshooting

| Problem | What to check |
|---------|--------------|
| **Backend unreachable / "Connecting..." forever** | Run `npm start`. Check that port 8000 isn't blocked by firewall. Check terminal for Python errors. |
| **"Before you begin" screen won't go away** | Configure a valid API key and click Test until you see a green checkmark. |
| **No characters or worlds on Home** | Create them in Studio. If you just installed, everything starts empty. |
| **Technique not appearing in narration** | Check: (1) technique is linked to the world in Studio, (2) technique is in the character's `base_techniques`, (3) technique name/ID matches exactly. Open Diagnostics to see what was retrieved. |
| **Item not resolving via `/give`** | Item must be linked to the world. Use the exact item name or ID. Check `library/items.json`. |
| **Portrait showing as broken image** | Re-upload the portrait in Studio. Avoid external portrait URLs from imported cards. |
| **Ollama not working** | Run `ollama serve` in a terminal. Pull the model: `ollama pull llama3.1:8b`. Check `OLLAMA_BASE_URL` in `.env`. |
| **Groq rate limit errors** | Set Token Budget to Moderate or Aggressive. Shorten your scene history. |
| **Studio changes not showing in play** | Save the world/character in Studio. Start a new run or reload — a world marked `studio_dirty` reloads on the next turn. |
| **RAG / memory not working** | Enable in world config. For semantic search, run Ollama with `nomic-embed-text`. For lore (Lane A), compile the NCE index from Studio. |
| **Slash command not working** | Commands are case-insensitive. Character names are matched loosely. Check spelling. Quotes around names with spaces: `/damage 10 "Yuji Itadori"`. |

---

## 23. Glossary

**Analyst** — Post-turn process that reads the narration and extracts state changes (items gained/lost, conditions applied, etc.) into the database.

**Architect** — AI process that extracts structured data from freeform text. Used for seed-to-world and seed-to-character creation, and for plaintext character import.

**BM25** — A text ranking algorithm used to retrieve the most relevant techniques and memories. Better than simple keyword search — rarer, more specific words get higher relevance scores.

**Classifier** — Fast check that determines whether a message contains state-relevant content. If not, the Analyst is skipped entirely (saves cost and time).

**Diagnostics** — Panel in the right rail showing exactly what was injected into the AI's prompt on the last turn. The primary debugging tool.

**God mode** — Settings option that lets you click and directly edit HP/energy values in the Vitals drawer.

**Hard rule** — A declarative constraint enforced by the Referee on every turn. Cannot be overridden by the AI's narration.

**Lane A** — Lore retrieval path. Uses the NCE (Narrative Context Engine) to surface relevant world lore based on the current scene.

**Lane B** — Memory retrieval path. Hybrid BM25 + semantic search over the session event log for relevant past events.

**Lane M** — Technique retrieval path. BM25 search over the character's permitted technique descriptions.

**Library** — The global collection of characters, techniques, items, and tracks. Worlds pull from the library.

**NCE (Narrative Context Engine)** — The compiled lore index for a world. Enables fast, relevant retrieval of world lore chunks during play. Compiled from Studio.

**Persona** — A portable player identity with no world-specific mechanics. Travels across worlds.

**Referee** — Fast LLM call that validates each turn before narration. Checks hard rules, technique permissions, and logical consistency.

**Session** — A single run of the simulation with its own history, state, and save file.

**Slug** — A short identifier for a world (e.g., `jjk`, `noir-detective`). Used as the folder name. No spaces, lowercase.

**system_math** — Section of `world config.json` defining HP/energy names, costs, cooldowns, and tier definitions. The mechanical rulebook for the world.

**Technique** — A defined ability with name, description, cost, and effects. Linked to worlds and characters. Only permitted techniques reach the narrator's context.

**Tier-1 blocks** — The structured state injected at the top of every prompt: character profiles, HP/energy, inventory, scene, history. This data is read directly from SQLite — it is never retrieved or recalled.

**Token budget** — Setting that controls how much context is sent to the AI per turn. Higher compression = lower cost, potentially lower quality.

**World** — A simulation environment with config, lore, linked characters, techniques, and items. Worlds are folders on disk (`worlds/<id>/`).