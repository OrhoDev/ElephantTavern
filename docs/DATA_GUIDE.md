# ElephantTavern - Data Authoring Guide

How to write **good** characters, worlds, techniques, and items - in **Studio** or **JSON**. This complements [USER_GUIDE.md](./USER_GUIDE.md) (how to use the app). For a **step-by-step first world**, start with [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md). For a **copy-paste ideal bundle** (`config.json`, `world.json`, cast stubs), see [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md). For a **fully populated exemplar** with every optional layer filled and NCE tuning explained, see [PERFECT_WORLD_GUIDE.md](./PERFECT_WORLD_GUIDE.md).

---

## Table of contents

1. [Core ideas](#1-core-ideas)
2. [Where data lives](#2-where-data-lives)
3. [Studio vs hand-edited JSON](#3-studio-vs-hand-edited-json)
4. [Characters](#4-characters)
5. [Personas](#5-personas)
6. [Worlds](#6-worlds)
   - [6a. Structured Locations](#6a-structured-locations-locationsjson)
   - [6b. World Starting Scenarios](#6b-world-starting-scenarios-scenariosjson)
7. [Techniques](#7-techniques)
8. [Items](#8-items)
9. [Music tracks](#9-music-tracks)
10. [Relationships & social data](#10-relationships--social-data)
11. [Hard rules vs lore](#11-hard-rules-vs-lore)
12. [Token discipline](#12-token-discipline)
13. [Checklists](#13-checklists)
14. [Anti-patterns](#14-anti-patterns)

---

## 1. Core ideas

**Data is law; the LLM is the camera.**

- Fields on a character or world are not “flavor suggestions.” They are what the engine **injects** into prompts and what slash commands **enforce**.
- If something is not in **Appearance**, **Inventory**, or an active **technique** entry, the narrator is instructed **not** to treat it as carried gear.
- Empty fields are **omitted** from prompts (no `"none"` spam). Write only what you need; leave the rest blank.

**Write for two readers:**

1. **The engine** - structured, consistent IDs, linkable library refs.
2. **The model** - short, concrete, testable sentences (not wiki essays in every field).

---

## 2. Where data lives

| Layer | Path | Holds |
|-------|------|--------|
| **Global library** | `library/characters/<id>.json` | Canonical character/persona records (one file per ID) |
| | `library/characters.json` | Legacy monolith - auto-migrated to per-file on first Studio list / API startup (`.bak` backup) |
| | `library/techniques.json` | Technique definitions |
| | `library/items.json` | Item definitions |
| | `library/tracks/` | Shared BGM |
| **Per world** | `worlds/<id>/config.json` | World rules, math, **ID lists** linking library |
| | `worlds/<id>/world.json` | Lore sections (setting, physics, factions…) |
| | `worlds/<id>/locations.json` | Structured spatial nodes (rooms, areas, parent map) |
| | `worlds/<id>/scenarios.json` | Opening scenario presets for deploy wizard |
| | `worlds/<id>/characters/<id>.json` | `{"_link": true}` stubs (linked) or full **overrides** (`is_override: true`) |
| | `worlds/<id>/characters.json` | Legacy monolith - migrated to per-file like the library |
| | `worlds/<id>/techniques.json` | Optional **patches** to library techniques |
| | `worlds/<id>/items.json` | Optional **patches** to library items |
| **Runtime** | Session SQLite | Live HP, inventory, scene, history |

**Linking pattern:** Worlds and characters store **IDs** (`base_techniques`, `inventory`, `config.techniques`, `config.items`). The engine merges library + world override files at load time.

### Example layout (characters)

```
library/
  characters/
    maki.json          # canonical card (all fields)
    gojo.json
  characters.json.bak  # after migration only - old monolith backup
  techniques.json
  items.json

worlds/
  jjk/
    config.json
    world.json
    locations.json          # new: spatial nodes
    scenarios.json          # new: opening presets
    characters/
      maki.json        # {"_link": true}  - linked stub, loads library/maki.json
      yuji.json        # full override + "is_override": true
    techniques.json
    items.json
```

**Stub vs override (on disk):**

| File contents | Meaning |
|---------------|---------|
| `{"_link": true}` | World cast entry; play merges from `library/characters/<id>.json`. Legacy `{}` stubs still work until migrated. |
| Full character JSON + `"is_override": true` | World fork; library base unchanged. |
| Full JSON in `library/characters/<id>.json` | Canonical card (Standalone scope). |

**Migration (one-time):** Opening Studio’s character list or starting the API splits legacy `library/characters.json` and `worlds/<id>/characters.json` into the layout above. Original megafiles rename to `characters.json.bak`. If you use git, commit `library/characters/` and `worlds/*/characters/` after the first run.

---

## 3. Studio vs hand-edited JSON

### Studio UI - what changed for authors

**Character creation and editing** use one **`CharacterEditor`** with an **Editing context** dropdown:

- **Global Template** (`standalone`) — library card; persona saves strip mechanics fields.
- **World context** — linked NPC: mechanical deltas → world `_patch`; persona: split-save (mind → library, mechanics → patch).

**World editor:**

- **Link library character…** — NPC cast stubs (personas cannot be linked here).
- **Your personas in this world** — provision any number; edit each via CharacterEditor pencil icon.
- No **Player template** section (removed); set persona mechanics in CharacterEditor.

**APIs:** `POST /api/studio/character/save`, `/link`, `/unlink`, `/delete`, `/promote`; `POST /api/studio/persona/provision`; `GET /api/studio/world/{id}/persona-instances`; GET `/api/studio/character` and `/api/studio/characters`.

**Play / deploy (not Studio):** World sessions enable **Referenced entities (Lane R)**
by default (lexical; semantic refs stay off unless Advanced). Character DM keeps Lane R
off. See [SYSTEM_ARCHITECTURE.md](./SYSTEM_ARCHITECTURE.md) §14.

### JSON on disk (authors)

| Layer | Format | Notes |
|-------|--------|--------|
| **On disk (authoritative)** | **JSON only** | `library/characters/<id>.json`, `worlds/<id>/config.json`, `world.json`, `characters/<id>.json`, techniques/items, session SQLite exports |
| **Engine prompts** | **YAML** | `engine/prompts/library.yaml` - kernel laws and protocols (not user content) |
| **Studio raw editor** | **JSON** | World lore and character bulk edit - same shape as on disk. |

The runtime **never** reads your character or world folders as YAML. (Internal engine prompts use `library.yaml`; that is not author content.)

| Use **Studio** when… | Use **JSON files** when… |
|----------------------|---------------------------|
| Creating/editing one entity at a time | Bulk find-replace across many NPCs |
| Uploading portraits / item icons | Pasting a large lore dump into `world.json` |
| Linking techniques/items via search | Scripted migration or generation |
| Analyst seed → fill fields | You already have a repo of ST cards as JSON |
| Import `.json` SillyTavern card | Hand-authoring `worlds/<slug>/` tree |

**If your data is already JSON:**

1. **Character** - Studio → Character → **JSON** toggle → paste → Save (or **Import** → upload `.json` card).
2. **World config** - Studio → World → **Paste config.json** → Load into form → **Save world**.
3. **World lore** - **Paste world.json**, **Lore sections → Paste sections**, or **JSON** toggle → **Save world**.
4. **Entity triggers / narrator examples** - **Entity triggers** or **Narrator examples** panel → **JSON** (saves directly).
5. **Full AI bundle** - **World identity** → **JSON** → full bundle object.
4. **Direct** - Write/edit per-character files: `library/characters/<id>.json` and `worlds/<id>/characters/<id>.json` (see §2). Restart session or wait for `studio_dirty` reload.
5. **API** - `POST /api/studio/character/save` with a JSON `character` object; `POST /api/studio/world/save` for lore chunks.

**Rules for JSON editing:**

- Valid UTF-8, `.json` extension, trailing commas **not** allowed.
- Prefer **Studio save** after manual JSON edits so `is_override` / library sync stay consistent.
- Reload the session (new run or next turn after `studio_dirty`) so `StateManager` picks up disk changes.
- Keep **IDs stable** (`kebab-case` slugs). Renaming an ID means renaming the file (`maki.json` → new slug) and updating every link; broken IDs break `config.techniques`, `base_techniques`, and `inventory`.
- To **link by hand**, create `worlds/<w>/characters/<id>.json` with `{"_link": true}` after the library card exists. To **fork**, copy the full card into that path and set `"is_override": true`.

**Studio raw mode** (Character / World editors): paste JSON → **Save** persists to disk. Switch back to **Form** to verify fields parsed.

---

## 4. Characters

### What a “good” character contains

A playable NPC or PC should let the engine answer, without guessing:

| Question | Field(s) |
|----------|----------|
| What do they look like? | `appearance` |
| How do they talk? | `speech_style` |
| What do they want in scenes? | `goals` |
| How do they fight? | `combat_behavior`, `base_techniques`, `state.unlocked_techniques` |
| What can they do mechanically? | Library technique IDs in `base_techniques` |
| What are they carrying? | `inventory` (library IDs or names) → `state.inventory` in play |
| Who do they care about in scene? | `state.relationships` |

Optional but useful: `age`, `gender`, `height`, `species`, `eye_color`, `fav_food`, `enemies`, `conditions`, `dialogue_templates`, `first_message`, `portrait`.

### What actually enters prompts

**Turn 0 (full profile)** - for each character in scene:

- Name, optional profile bits (gender, height, …)
- **Appearance**
- **Inventory** (compact list)
- **Goals**, **Psychology**, **Speech style**
- **Base / unlocked techniques** (IDs/names)
- Expanded **dialogue_templates** (if set)

**Later turns (pruned profile)** - every turn still gets:

- **Appearance** (gear lock)
- **Inventory** (shorter cap)
- **Goals** and **Speech style** (social voice + agenda)
- **Combat behavior** (trimmed ~240 chars)
- **Techniques** lists
- **Scene stance** (relationships/enemies vs everyone in scene, including the PC)
- **Psychology** (trimmed ~420 chars)
- **Voice anchor** or full example dialogue if the character has not spoken recently

**NPC decision pass** (separate prompt) uses:

- Goals, enemies, psychology, speech-relevant example dialogue, combat behavior, techniques
- **`<social_map>`** for everyone in scene (PC + NPCs), not NPC-to-NPC only

So: put **fight-relevant** truth in `combat_behavior` and techniques; put **voice** in `speech_style` and psychology; put **look** in `appearance`.

### Field-by-field writing tips

#### `name`

- Display name as you want it in prose: `Yuji Itadori`, not `yuji_itadori`.
- JSON **key** (file id) is slugified: `yuji_itadori` - stable, lowercase, underscores.

#### `appearance`

- **Concrete and visible:** clothing, injuries, weapons **on the body**, silhouette, distinguishing marks.
- **Not** a full backstory (that belongs in psychology/background).
- Good: *"Black uniform jacket, white hair, Six Eyes visible; no weapon drawn."*
- Weak: *"A powerful sorcerer who suffered tragedy."*

#### `personality` / `psychology_and_rp`

- `personality` is the short summary; `psychology_and_rp` can be deeper. If both exist, psychology wins in NPC prompts.
- Write **behavioral rules**: what they do under stress, what they refuse, how they misread social cues.
- Good: *"Defuses with humor until allies are threatened; then stops talking and closes distance."*

#### `speech_style`

- Diction, sentence length, taboos, catchphrases - **examples help**.
- Good: *"Short clauses. No honorifics. Swears when CE spikes."*

#### `combat_behavior`

- **Always loaded** (pruned). This is your combat AI brief.
- Include: range preference, risk tolerance, when they spend resource, what they do when low HP.
- Good: *"Opens with mobility tool; commits finisher only if ally is down or target is sealed."*

#### `goals` / `enemies`

- **Goals:** active agenda strings the decision model can plan against.
- **Enemies:** faction or names they will aggress toward.

#### `base_techniques` / `state.unlocked_techniques`

- Prefer **library IDs** (`blood-manipulation`), not display names, when linked in Studio.
- `base_techniques` = innate kit; `unlocked_techniques` = learned or situational extras.
- Technique **descriptions** live in the library; retrieval pulls them when relevant - you do not need to paste full technique text on the character.

#### `inventory`

- Prefer library item **IDs** with `qty`:

```json
"inventory": [
  { "id": "grade-1-cursed-tool", "qty": 1 },
  { "id": "healing-potion", "qty": 3 }
]
```

- Plain strings still work for one-off loot: `"Rusty key"`.
- Runtime picks up in `state.inventory`; `/give` and play modify **state**, not the world file.

#### `state.relationships`

- Map **other character name → stance string** (see [Relationships](#10-relationships--social-data)).
- Only relationships toward **present** NPCs matter in the decision prompt.

#### `mes_example` / `example_dialogue` (Studio: **Example dialogue**)

- **This is the main voice field.** Injected into narrator prompts **every turn** (full on turn 0, trimmed later) and into **NPC decision** prompts.
- Use SillyTavern-style placeholders: `{{char}}`, `{{user}}` - or `{character}`, `{user}`.
- Write 2–6 lines showing how they speak under pressure. Label: *voice reference - do not copy verbatim*.

Example:

```
{{char}}: "You're late."
{{user}}: "Traffic."
{{char}}: "Traffic isn't an excuse. Sit."
```

#### `dialogue_templates`

- Optional extra lines; merged with `mes_example` if both are set.
- Same placeholders as above.

#### `first_message`

- Used when **starting a session** (bootstrap chat), not every narration turn.
- Good for opening beat; does not replace `mes_example` for ongoing voice.
- `"quoted speech"` = dialogue; plain unmarked prose = narration; `'single quotes'` = thought; `*asterisks*` = action. Do not wrap the entire mixed message in one outer pair of quotes — the play UI styles each part separately.
- `{{user}}` and `{{char}}` placeholders expand at session start (`{{user}}` needs a player name from the Character DM wizard).

#### `scenario` and `starting_scenarios`

Worlds own opening presets (`scenarios.json`). Character cards may also carry
`starting_scenarios` — including alternate greetings mapped from SillyTavern imports.

- **`scenario`** — legacy single opening string. Deploy can still send it if the
  player picks it.
- **`starting_scenarios`** — `{ "title", "scenario" }[]`. Shown in **Deploy** only.
  Quick Talk/Play never auto-selects a preset.

Neither field is required. Character DM openings also come from `first_message`.

#### Profile bits (`age`, `gender`, `height`, `species`, `eye_color`, `fav_food`)

- Optional metadata injected on **turn 0** full profile (name line + compact profile bits).
- Safe to omit; include when the model should not guess demographics.
- Studio forms may not expose every profile field — paste via Character editor **JSON** toggle.

#### World ensemble bank (`dialogue_exchanges.jsonl`) — legacy

- **Optional.** Multi-character scripted exchanges when 2+ NPCs share a scene — different from per-character `mes_example` (voice) and `examples.json` (narrator tiers).
- No Studio form; import via **full bundle** if needed. Most authors rely on character **Example dialogue** instead.
- See `engine/dialogue_bank.py` for format.
- Selected by who is in scene + combat/downtime + tier; injected as `<ensemble_examples>` for **chemistry**, not single-character voice.
- Use when you need "how Nobara and Shou banter together," not "how Choso talks."

#### `portrait`

- Upload in Studio (library or world path). Avoid dead `via.placeholder.com` URLs.
- Used in UI/HUD, not dumped into narrator prompts.

#### Character card import (SillyTavern PNG/JSON)

Full-engine import uses `engine.card_parser` (JSON V1/V2/V3; PNG `chara`/`ccv3` in
tEXt, zTXt, or iTXt). Same-name imports **duplicate** (`slug_2`) unless the author
confirms replace. Card-native fields are preserved; ElephantTavern-only gaps
(`speech_style`, `combat_behavior`, `goals`, …) stay empty rather than filled with
placeholder copy. Alternate greetings become optional `starting_scenarios`. Character
books land in `worlds/<id>/lorebooks/` and are copied into Character DM sandboxes.
Studio can **Fill missing fields with AI** after import; that merge only writes empty
fields and never invents technique/item catalog links. **Serverless Mobile Mode** uses a reduced
PNG parser and does not claim this parity.

### Example (minimal but solid)

```json
{
  "name": "Mika Tanaka",
  "appearance": "Worn courier leathers, bandaged left hand, short blade on hip.",
  "personality": "Dry, observant, allergic to bullshit.",
  "psychology_and_rp": "Trust is earned in small proofs. Bails if the plan has no exit.",
  "speech_style": "Understated. Asks one precise question at a time.",
  "combat_behavior": "Fights to disengage unless cornered; uses smoke and throws.",
  "goals": ["Deliver the parcel", "Stay anonymous"],
  "enemies": ["City watch"],
  "base_techniques": ["smoke-step", "needle-throw"],
  "inventory": [{ "id": "sealed-parcel", "qty": 1 }],
  "state": {
    "form": "base",
    "conditions": [],
    "unlocked_techniques": [],
    "relationships": {
      "Ken": "Employer (distrust)"
    }
  }
}
```

### World linking (characters)

Characters are **reusable blocks**: one canonical card in the library, linked into any number of worlds.

| Layer | Path | Meaning |
|-------|------|---------|
| **Library base** | `library/characters/maki.json` | Canonical “Maki” (or any NPC/PC card). Edit in Studio → **Standalone**. |
| **World stub** | `worlds/<w>/characters/maki.json` → `{"_link": true}` | Linked into this world; play loads library base until you fork. |
| **World override** | same path → full record + `"is_override": true` | World-specific fork (JJK Maki vs MHA Maki). Library base unchanged. |

**Studio workflow** (unchanged - storage is per-file under the hood)

1. Create or import the character in **Standalone** (library).
2. Open the target **World** → **Characters in this world** → **Link library character…**
3. To fork for that setting only, open the character **from that world** and save - Studio writes an override, not a new library ID.
4. **Unlink** removes the world entry only; **Delete** from Standalone removes the library card (and breaks links that depended on it).

**API:** `POST /api/studio/character/link` with `{ world_id, char_key }` adds a stub without copying JSON. Personas (`type: "persona"`) cannot be linked as cast - they are player shells.

Use overrides for “same person, different timeline/power scale” without duplicating the global library entry.

---

## 5. Personas

**Personas** are player shells (`type: "persona"`), always **standalone** library.

**Include:** name, personality, speech, background, portrait, first message, example dialogue.

**Stripped on save:** `world_fields`, `base_techniques`, `goals`, `enemies`, `inventory`.

Use personas when **you** are the constant across worlds; use a **character** when the PC is defined inside a setting (stats, techniques, gear).

### Persona world instances

When a persona enters a campaign world, the engine provisions `worlds/<world>/characters/<persona_id>.json`:

```json
{
  "_link": "my_persona",
  "_patch": {
    "type": "persona",
    "persona_instance": true,
    "base_techniques": ["starter-tech"],
    "state": { "stats": { "hp": 100, "max_hp": 100 } }
  }
}
```

- **Mind** (personality, speech, appearance) always loads from `library/characters/<persona_id>.json`.
- **Mechanics** live in the world patch only (`base_techniques`, `inventory`, `world_fields`, `goals`, `state.stats`, etc.). On first provision, vitals default from `system_math`; techniques/goals start empty until you edit them.
- **Any number of personas per world** — a persona is just a character you play, so a world can hold several and different chats in that world can each pick a different one. Add via Studio → World → **Your personas in this world**.
- **Studio save (split-save):** editing a persona in **world context** writes mind → library, mechanics → world patch. **Global Template** context edits the library card only (mechanics stripped on save).
- Edit mechanics in **CharacterEditor** (pencil on the persona row) with **Editing context** set to that world, or Home → **Set up character** before deploy.
- At play init, **persona play:** `user_character` and `persona_id` both set to the library persona id — mind from library, mechanics from the world patch. **World character play:** `user_character` is a cast id; no `persona_id` — you play that NPC as-is (stats, techniques, inventory). Personas and cast PCs are separate; there is no mind/body overlay.
- **API:** `POST /api/studio/persona/provision`, `GET /api/studio/world/{world_id}/persona-instances`.

---

## 6. Worlds

### What a good world contains

| Piece | Purpose |
|-------|---------|
| `config.json` | Simulation law: tone, math, retrieval, linked libraries |
| `world.json` | **Lore** the NCE/RAG can pull (setting, factions, physics) |
| Linked techniques/items/tracks | Playable content catalog for this setting |
| Cast in Studio | PCs and NPCs with stubs or overrides |
| `intro_message` (in `world.json`) | Optional opening line when session starts |

### `config.json` - write for the engine

**Must-have for mechanics worlds:**

- `system_directive` - **Narrator orders:** what the sim **is**, what it must **track**, and how to write. Injected every turn at the top of the narrator prompt.
- `narrator_style` - Legacy prose-voice slot. Play-time and Studio save fold it into `system_directive`.
- `system_math` - HP/energy labels, tier costs/cooldowns, trait overrides.
- `terminology` - Rename “magic” / “ultimate” for your setting.
- `techniques` / `items` / `tracks` - Arrays of **library IDs** enabled in this world.

**Optional but powerful:**

- `forbidden_words` - Clichés to ban (see JJK example: “the air shimmers”).
- `character_schema` - Per-character **setting identity** (e.g. `curse_grade`, `clan`, `rank`) - not combat mechanics. Define in Studio → World → **Character schema**; fill per card under **World fields**. Values inject into `<active_entities>` narrator profiles as `**Curse Grade:** …`. Empty schema is valid.
- `rag` / `nce` - Retrieval tuning. **Defaults are relaxed for normal play**; use `system_runtime.token_economy: "moderate"` or `"aggressive"` only for free-tier API limits.
- `rag.embedding_provider` - `auto` (default: OpenAI key → Gemini key → Ollama), or `ollama` / `openai` / `gemini`.
- `rag.embedding_model` - e.g. `nomic-embed-text`, `text-embedding-3-small`, `text-embedding-004`.
- `rag.embedding_dimensions` - default `768` (sqlite-vec session memory; OpenAI accepts `dimensions: 768`).
- `system_runtime.token_economy` - Session preset: `off` (default play), `moderate`, or `aggressive` (Groq free-tier TPM). Not required for paid APIs.

Example directive style:

> *"You simulate a post-collapse salvage economy. Track scarcity, reputation, and injuries. Death is permanent."*

Not:

> *"Be creative and have fun :)"*

### `world.json` - write for retrieval

Lore is stored as **named sections** (keys → markdown-ish text). Studio merges chunks into sections like `chunk_0`, `physics`, `factions`.

**Good lore section:**

- **Scoped** - one topic per key (`physics`, `factions`, `locations`).
- **Bullet or numbered rules** the model can cite.
- **Keywords** in the text that match what players will type (faction names, place names).

**Weak lore section:**

- One 40k-word essay in a single key (retrieval will only pull slices - structure helps).
- Duplicate info across ten keys (confuses salience).

Example structure:

```json
{
  "intro_message": "Rain hammers the neon quarter. Your contact is late.",
  "setting": "Year 2140. Orbital habitats...",
  "factions": "1. Dock Union - controls airlocks...\n2. Grey Ledger - ...",
  "physics": "FTL corrupts biology over 3 jumps..."
}
```

### World-local overrides

`worlds/<w>/techniques.json` and `items.json` **patch** library entries by ID:

```json
{
  "blood-manipulation": {
    "description": "In THIS campaign, blood techniques require open wounds on self..."
  }
}
```

Only include keys you want to differ from global. Empty strings do not override.

**Studio — three JSON paths (do not mix intent):**

| What you paste | Where | Result |
|----------------|-------|--------|
| Sparse patch object | World → Techniques / Items → JSON | Merges into `worlds/<w>/techniques.json` or `items.json` |
| Keyed catalog object (`{ "id": { name, description, … } }`) | World → Techniques / Items → JSON | Imports to `library/*.json` + links ids to `config` |
| Array of definitions (`[{ name, root_concept, … }]`) | World → Techniques / Items → JSON | Provisions via Architect pipeline + links to world |
| Full library catalog | Technique / Item **library** → JSON | Creates/updates global library only (link in world separately) |

**Link** (combobox) adds library IDs to `config.json` without pasting JSON. **Test catalog** probes load + Lane M retrieval for linked techniques.

**Characters sidebar:** search by name/id; filter by world scope (All grouped, Personas, Unlinked, per-world).

**Three layers (do not mix):**

| Layer | Where | Purpose |
|-------|--------|---------|
| Global definition | `library/techniques.json`, `library/items.json` | Canonical catalog shared across worlds |
| Campaign patch | `worlds/<w>/techniques.json`, `worlds/<w>/items.json` | Override description/cost/etc. for this world only |
| Character progression | SQLite `attributes` (`technique.<id>.level`) | Runtime skill level; template text stays static |

Progression example (set via memory graph / slash commands during play):

- Attribute key: `technique.smoke-step.level` → value `3`
- Prompt shows: `smoke-step (Lv 3)` under **Base Techniques**; static description still comes from catalog + patch via retrieval.

**Post-turn analyst (memory extraction)** only commits allowlisted keys: `status.mood`, `status.condition`, `location.current`, `inventory.*`, `knowledge.*`, `technique.<id>.level`, plus relations and milestones. Micro-narration fields (posture, jaw, eye movement, etc.) are dropped. Max 4 attribute changes per turn. Locations must be concrete place names, not "same location as X".

**Verify Studio changes apply:** `POST /api/studio/world/<world_id>/catalog-verify` with `{ "query": "...", "allowed_techniques": ["id"] }` returns resolved counts and retrieval hits. Active play sessions reload catalog on the next turn when `studio_dirty` is set (library link/patch/save).

### `examples.json` (advanced)

Narration few-shot examples per tier (`downtime`, `tier1`, …). Edit when you want the narrator to mimic specific XML/analysis format. Most authors can ignore until tuning output shape.

### 6a. Structured Locations (`locations.json`)

**Locations** are spatial metadata for multi-room scenes and long-term world memory. Unlike a lore section in `world.json`, structured locations define:
- **Discrete rooms/areas** the session can move between
- **Parent map** (which locations contain sub-locations)
- **Descriptions** for `/location` command and context injection

**On disk:** `worlds/<id>/locations.json`

```json
[
  {
    "id": "apartment",
    "name": "The Apartment",
    "description": "Modest studio above the neon quarter, neon signs bleeding through the windows.",
    "parent": null
  },
  {
    "id": "kitchen",
    "name": "Kitchen",
    "description": "Cramped galley kitchen with a synthetic counter.",
    "parent": "apartment"
  }
]
```

**Studio editor:** World → **Structured Locations** panel. Add/remove locations; edit name and description.

**Runtime:**
- Player or Narrator can run `/location "Kitchen"` to set scene context.
- Characters get a `location.current` attribute stored in memory.
- Session snapshot includes location map for multi-room recall.
- Locations are **not** NCE-indexed; they are spatial metadata, not lore retrieval.

**Difference from lore `"locations"` section (deprecated in `world.json`):**
- **Lore section:** prose paragraphs about places, retrieved via keywords during narration (NCE).
- **Structured locations:** discrete spatial nodes, tracked as scene state, not semantic retrieval.

Use **Structured locations** for multi-room dungeons, mansions, or towns. Use **lore sections** for ambient geography and cultural details.

### 6b. World Starting Scenarios (`scenarios.json`)

**Scenarios** are preset opening conditions players can pick from when launching play in a world.

**On disk:** `worlds/<id>/scenarios.json`

```json
[
  {
    "title": "First Contact",
    "scenario": "You receive a mysterious message on an encrypted channel. The secure line crackles to life."
  },
  {
    "title": "Betrayal",
    "scenario": "An ally has disappeared. Factions are closing in. Three days — that's how long Mika's been gone."
  }
]
```

**Studio editor:** World → **Scenarios**. Title + opening text.

**Deploy usage:** Step 2 of the deployment wizard shows a picker if the world has scenarios.

World scenarios are campaign openings ("The city is under lockdown"). Do not put openings on character cards — those belong here.

---

## 7. Techniques

### What a good technique entry contains

| Field | Role |
|-------|------|
| `id` | Stable slug (`domain-expansion-void`) |
| `name` | Display name |
| `description` | **Mechanics text** for retrieval + narrator |
| `cost` | Optional resource hint (shown in Studio, appended in retrieval) |
| `requirements` | When it is legal |
| `tags` | Filter/search (`offensive`, `domain`) |

### How techniques reach prompts

- Characters list **allowed** technique IDs.
- Each turn, **BM25 retrieval** picks relevant techniques from those IDs (not the whole library).
- Descriptions are **budget-capped** (`technique_text_max_chars` / token preset).

So descriptions should be **dense and structured**, not prose stories.

### Recommended description format (JJK-style)

The shipped JJK library uses a consistent pattern:

```
ROOT. <one-line identity>
MECHANISM: <how it works>
OUTPUT: <what happens on success>
LIMITATION: <costs, failure, cooldown narrative>
```

Sub-techniques can use `RootName:SubName` keys in data; retrieval respects prefix rules.

Example:

```json
{
  "id": "smoke-step",
  "name": "Smoke Step",
  "description": "ROOT. Short-range reposition via smoke burst. MECHANISM: Expends 8 CE to create a 3m smoke shell. OUTPUT: User may move to line-of-sight within 15m. LIMITATION: Cannot pass sealed barriers; second use same turn costs double CE.",
  "cost": "8 CE",
  "requirements": "Must have smoke source or Smoke Tag item",
  "tags": ["movement", "stealth"]
}
```

### Linking

1. Create in **Studio → Techniques**.
2. **World Editor** → link to world (`config.techniques`).
3. **Character Editor** → add to `base_techniques` (and optionally `unlocked_techniques` in JSON).

### Common mistakes

- Putting technique prose only in `combat_behavior` but not in the library (retrieval never sees it).
- Listing a technique on the character that is **not** linked to the world (ID missing from catalog).
- Description that only says *"a powerful attack"* - retrieval cannot distinguish it from fifty others.

---

## 8. Items

### What a good item entry contains

| Field | Role |
|-------|------|
| `name` | Display |
| `slot` | `weapon`, `consumable`, `key`, … |
| `prompt_blurb` / **AI hint** | **One line** injected when carried (cheap) |
| `description` | Studio / author reference; long lore OK |
| `effects` | Mechanical notes; fallback for blurb if empty |
| `attributes` | Freeform key/value (`damage`, `rarity`) - UI/metadata, not auto-prompt |
| `tags` | Search/filter |
| `stackable` | Whether stacks merge |
| `default_qty` / **Starting count** | Default when linking to character or `/gadd` |
| `image` | Icon for HUD |

### How items reach prompts

- **Always:** character **Inventory** line lists names (and quantities).
- **When carried:** optional `<carried_item_detail>` with **AI hint** (or trimmed description) - budget-limited.
- **Global stash:** same for `global_inventory` items.

Write **AI hint** as the single sentence the narrator must respect:

> *"Healing potion - restores a small amount of HP once per fight; glass vial."*

Put backstory in **description**, not in the hint.

### Character inventory

```json
"inventory": [
  { "id": "healing-potion", "qty": 2 },
  "Rusty gate key"
]
```

`/give "Name" "healing-potion"` resolves library metadata into `state.inventory`.

### World overrides

Same as techniques - patch `prompt_blurb` or `description` per world in `worlds/<w>/items.json`.

---

## 9. Music tracks

- **Global library:** `library/tracks/` + `metadata.json`.
- **Link** to world via `config.tracks` ID list.
- Tags (combat, calm, boss) help you pick in UI - not sent to narrator.

Legacy worlds may still have `worlds/<w>/tracks/*.mp3` only; prefer library + links for new work.

---

## 10. Relationships & social data

**Storage:** Relationships are stored as **triples** in Studio and compiled to `state.relationships`:

**Studio UI:** World → **Relationships** panel. Add triples: toward (character name), predicate (role/stance), optional **context** (backstory).

**On disk in character's `state.relationships`:**

```json
"relationships": {
  "Yuji Itadori": "Younger brother (protective)",
  "Kenjaku": "Enemy (obsessive)"
}
```

**Relationship backstory (optional `context` field):**

Stored in SQLite `relationship_memos` table; injected when characters **co-present** in scene.

```json
{
  "subject": "Gojo",
  "predicate": "mentor_toward",
  "object": "Yuji",
  "context": "Took him under wing after absorbing Sukuna. Protective but demanding."
}
```

**Tips:**

- Use names that match roster **display names** exactly.
- Stances should imply **behavior**: *"Ally (will flank)"* not *"friend"*.
- **Context** is optional but rich—use it for relationship history the narrator should know.
- Decision pass only uses edges to **other NPCs in scene** — no need to list the whole cast.
- When characters co-present, their `context` backstory is injected into the social map for NPC decisions.

---

## 11. Hard rules vs lore

| | **Lore** (`world.json`, NCE) | **Hard rules** (`/api/rules`) |
|---|------------------------------|-------------------------------|
| **Purpose** | Setting truth, retrieved when relevant | Always-on constraints |
| **Length** | Can be long (chunked) | Keep **short** |
| **Example** | How CE works | *"Never speak for the PC."* |

Put “how the world works” in lore; put “what the model must never do” in hard rules.

---

## 12. Token discipline

Everything you write has a **cost**:

| Data | Cost profile |
|------|----------------|
| Character appearance + inventory | Every turn (pruned) |
| Character psychology | Turn 0 + NPC decisions |
| Technique descriptions | Retrieved subset per turn |
| Item AI hints | Only **carried** items + stash |
| Lore | Retrieved slices (NCE/RAG), not full dump |

**Practices:**

- Duplicate facts in one canonical place (technique in library, not also 2k chars on character).
- Use **Moderate/Aggressive** token preset while testing bloated worlds.
- Prefer library **IDs** over embedding full text on characters.
- Romance/slice RP styles **suppress inventory** blocks when `rp_style` is `romance` or `slice` (and when `systems.inventory` is off) - do not rely on gear prompts in those modes.

### RP style (`rp_style`)

Set at session init (`balanced` | `romance` | `slice` | `tactical`). It is injected into the narrator `<turn_frame>` and influences defaults:

| Style | Typical effect |
|-------|----------------|
| `balanced` | Default - mechanics + social mix. |
| `tactical` | Emphasizes combat/mechanics in prompts. |
| `romance` / `slice` | Softer mechanical friction; inventory prompt blocks suppressed unless you explicitly enable `systems.inventory`. |

Explicit **Deployment / Setup toggles** (`systems.inventory`, `systems.techniques`, …) override style-derived defaults. The Setup UI may not expose every style yet; the API accepts `rp_style` on `/api/init`.

---

## 13. Checklists

### Before publishing a persona (per world)

- [ ] Persona card in library (`type: "persona"`) with voice fields complete
- [ ] Provisioned in target world (**Your persona in this world**)
- [ ] Mechanics set in CharacterEditor (world context): vitals, techniques, inventory, goals
- [ ] Technique/item IDs exist in library and world link lists
- [ ] Each persona you intend to play in that world is provisioned (a world may hold several)

### Before publishing a character

- [ ] `appearance` describes visible gear/body
- [ ] `speech_style` is distinct from `psychology_and_rp`
- [ ] `combat_behavior` fits pruned length (~2–4 sentences of substance)
- [ ] `base_techniques` IDs exist in library **and** world `config.techniques`
- [ ] `inventory` IDs exist in library **and** world `config.items` (if library items)
- [ ] Portrait uploaded or intentionally omitted
- [ ] Relationships use names that match other cast members
- [ ] Playtest one scene: `/inv`, `/damage`, narration respects gear
- [ ] If you hand-edit disk: card lives at `library/characters/<id>.json`; world link is `worlds/<w>/characters/<id>.json`

### Before publishing a world

- [ ] `system_directive` (narrator orders) states simulation contract and voice in ≤120 words
- [ ] `system_math` labels match your fiction (HP/CE/Mana…)
- [ ] Lore split into topical `world.json` keys
- [ ] Techniques/items **linked** in config, not only defined in library
- [ ] At least one PC and one NPC linked and playtested
- [ ] `intro_message` set if you want a guided opening

### Before adding a technique

- [ ] Description has ROOT + mechanism + limitation (or equivalent structure)
- [ ] Linked to world; granted to at least one test character
- [ ] Retrieval test: mention technique keyword in play, check Systems → retrieval debug

### Before adding an item

- [ ] AI hint is one clear sentence
- [ ] Linked to world; on a test character or given via `/give`
- [ ] Icon uploaded if HUD matters

---

## 14. Anti-patterns

| Anti-pattern | Why it hurts |
|--------------|--------------|
| Novel in every field | Token bloat; pruned fields drop psychology anyway |
| Techniques only in prose backstory | Retrieval never fires; engine allows wrong abilities |
| Same item name, different meanings | Use library IDs |
| Changing technique/item IDs without updating links | Silent missing data |
| `appearance` lists items not in `inventory` | Gear lock contradicts; model confusion |
| Lore that contradicts `system_math` | Narrator vs referee conflict |
| Placeholder portraits | Broken HUD, 404 noise |
| `"Not specified."` everywhere | Prefer **empty** - engine skips empty fields |
| 50 techniques on one character | Permission list huge; retrieval noisy - curate kit |
| World with no `config.techniques` but huge legacy `techniques.json` only | Works in legacy mode; prefer ID lists + library for new worlds |

---

## Quick reference - field → prompt

| Field | Narrator (PC/NPC) | NPC decisions | Retrieval |
|-------|-------------------|---------------|-----------|
| appearance | Every turn | - | - |
| inventory | Every turn | - | - |
| combat_behavior | Every turn (trimmed) | Yes | - |
| psychology / personality | Turn 0 / decisions | Yes | - |
| speech_style | Turn 0 | - | - |
| goals / enemies | Turn 0 / decisions | Yes | - |
| base_techniques | Listed | Yes | Technique body |
| technique description | If retrieved | - | BM25 |
| item AI hint | If carried | - | - |
| world lore | If retrieved | - | NCE/RAG |
| hard rules | If active | - | - |

---

*Write less, structure more, link everything through IDs - the engine does the rest.*
