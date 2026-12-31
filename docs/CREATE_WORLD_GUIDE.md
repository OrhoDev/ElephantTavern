# Creating a World From Scratch

Step-by-step guide for building a playable ElephantTavern world: lore, characters, techniques, items, and how to load it into the app.

**Related:** quality / wiki conversion → [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md) · playing → [USER_GUIDE.md](./USER_GUIDE.md) · on-disk shapes → [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md)

**Reference world on disk:** `worlds/ashfall_crossing/`. `library/characters/` and `library/techniques.json` also hold live examples.

---

## Quick path (Studio, ~30 min)

1. **Studio → Worlds → New** - slug + display name → Save (mechanics + lore on by default; empty technique/item allow-lists ready).
2. **Lore** - paste setting into world sections (or Analyst on a prose dump) → Save lore.
3. **Techniques / Items** - create in library tabs; saving a character with grants **auto-adds** missing ids to the world allow-list (or use lint **Add to world** one-click fixes).
4. **Characters → Standalone → New** (or Home / Studio **Import** for a SillyTavern PNG/JSON card) - appearance, speech, combat, grants → portrait → Save.
5. **World → Link library character…** for each cast member.
6. **Lint** in the World editor (integrity + one-click fixes) → Save → **Home** and click the world card to open Deploy.

Hand-editing JSON is optional; Studio and disk use the same files (see § [Studio vs JSON files](#studio-vs-json-files)).

In-app: Studio **?** opens a guided tour.

**First-time players:** open the seeded **Crossing Gate** chat on Home (Jordan Reed at the gate) before authoring your own world.

---

## Table of contents

1. [What you are building](#what-you-are-building)
2. [Two ways to author](#two-ways-to-author)
3. [Before you start](#before-you-start)
4. [Recommended build order](#recommended-build-order)
5. [How IDs connect](#how-ids-connect)
6. [Step 1 - World shell (`config.json`)](#step-1--world-shell-configjson)
7. [Step 2 - Lore (`world.json`)](#step-2--lore-worldjson)
8. [Step 3 - Techniques](#step-3--techniques)
9. [Step 4 - Items](#step-4--items)
10. [Step 5 - Characters](#step-5--characters)
11. [Step 6 - Link cast into the world](#step-6--link-cast-into-the-world)
12. [Step 7 - Optional extras](#step-7--optional-extras)
    - [Hard rules](#hard-rules)
    - [Structured locations](#structured-locations-locationsjson)
    - [Starting scenarios](#starting-scenarios-scenariosjson)
13. [Step 8 - Load into ElephantTavern & playtest](#step-8--load-into-elephanttavern--playtest)
14. [Data shapes (quick reference)](#data-shapes-quick-reference)
15. [Studio vs JSON files](#studio-vs-json-files)
16. [Common mistakes](#common-mistakes)
17. [Ship checklist](#ship-checklist)

---

## What you are building

A world is a **folder** under `worlds/<id>/` plus **shared library** entries the world links to by ID.

| Piece | Where it lives | What it does |
|-------|----------------|--------------|
| World rules & math | `worlds/<id>/config.json` | Tone, HP/energy, linked technique/item/track IDs |
| Lore | `worlds/<id>/world.json` | Setting truth; compiled into `nce_index.json` for retrieval |
| Cast | `worlds/<id>/characters/<id>.json` | Stubs (`_link`) or world-specific overrides |
| Technique defs | `library/techniques.json` (+ optional `worlds/<id>/techniques.json` patches) | Mechanical text the engine retrieves (Lane M) |
| Item defs | `library/items.json` (+ optional world patches) | Inventory, `/give`, gear-lock hints |
| Character cards | `library/characters/<id>.json` | Canonical NPC/PC data |
| Personas | `library/characters/<id>.json` with `"type": "persona"` | Player identity shells (not world cast) |

**Rule of thumb:** define content in the **library**, then **link IDs** in the world `config.json` and on each character.

---

## Two ways to author

| Path | Best for |
|------|----------|
| **Studio-first** | First world, portraits, import SillyTavern cards, Analyst assist on lore paste |
| **Files-first** | Bulk edits, scripted generation, git-friendly diffs across many NPCs |

Both paths write the **same JSON on disk**. Studio is an editor over `library/` and `worlds/<id>/`.

### Studio walkthrough (first world, no JSON)

1. **Home → Studio → Worlds → New world** - enter slug (e.g. `ashfall_crossing`) and display name → **Save**.
2. **World editor** - paste lore into **Lore sections**, or **Paste world.json** / **JSON** toggle → **Save world**. Optional: **Run Analyst** on a prose dump.
3. **Studio → Techniques → New** - create each ability → **Save**. Return to world → link technique ids in world config (form or raw).
4. **Studio → Items → New** (if needed) - same pattern.
5. **Studio → Characters → Standalone → New** (or **Import** ST card) - fill appearance, speech, combat, techniques, inventory → upload portrait → **Save**.
6. **Studio → Worlds → your world → Link library character…** - adds cast stubs (`_link: true` on disk).
7. **Home → Deploy** on your world - pick persona, starting scene, which NPCs are in the opening scene → **Launch**.

Hand-editing JSON is optional at every step; use it when you need bulk changes or git diffs.

---

## Before you start

1. Run the app (`python scripts/start.py`, or `npm start` for the Vite loop).
2. **Settings** → API keys + **Embeddings** (memory search uses this).
3. Pick a **world id** (slug): lowercase, underscores ok, e.g. `ashfall_crossing`. Folder name = `worlds/ashfall_crossing/`.
4. Decide **mechanics** (`mechanics: true` → HP, techniques, combat) vs **lore-only** (`mechanics: false`).

### Lore-only worlds

Set `"mechanics": false` in `config.json`. You can skip techniques, `system_math` tiers, and combat fields on NPCs. Still write `world.json` lore and character **voice** fields (`speech_style`, `mes_example`). Deploy works the same; slash commands like `/location` are optional (for spatial tracking without combat rules).

---

## Recommended build order

Do steps in this order so links never point at missing IDs:

1. Create the world shell (`config.json`).
2. Write core **lore** in `world.json`.
3. Add **techniques** to the library → link in `config.techniques`.
4. Add **items** (if any) → link in `config.items`.
5. Create **characters** in the library.
6. **Link** characters into the world cast.
7. Grant techniques/items on each character.
8. Optional: tracks, hard rules, cover.
9. **Deploy** from Home and playtest.

### Lazy JSON path (paste-first authors)

Most authoring happens **outside** the world form UI:

1. **Library** — paste characters (`library/characters/<id>.json`), techniques, and items (Technique/Item library → JSON, or bulk import).
2. **World shell** — create slug in Studio; paste `config.json` + `world.json` (Architect buttons or Simulation / Lore JSON).
3. **Link** — world `config.techniques` / `config.items` lists + **Link library character** for cast; or paste keyed catalog JSON in world Techniques/Items (auto-import + link).
4. **Optional layers** — `world_lore.json`, patches (Entity triggers, sparse technique/item overrides).
5. **Persona** — library persona card + provision into world → edit mechanics patch.

Copy the wired example from `worlds/ashfall_crossing/`.

---

## How IDs connect

Three places must agree for techniques and items:

```
library/techniques.json     →  defines "ember-lance"
worlds/<w>/config.json      →  "techniques": ["ember-lance"]   (world allows it)
library/characters/x.json   →  "base_techniques": ["ember-lance"]   (character may use it)
```

If the character lists an ID but `config.techniques` does not, retrieval and permissions silently fail. Same pattern for `items`. **Studio auto-links** grants on character save when the id exists in the global library; lint also offers one-click **Add to world** for allow-list gaps.

**Character file id = filename stem:** `ren_kade.json` → id `ren_kade`. Renaming the file without updating links breaks deploy and `/give`.

---

## Step 1 - World shell (`config.json`)

### In Studio

Home → **Studio** → **Worlds** → **New world** → enter slug + display name → **Save**.

### By hand

```json
{
  "world_name": "Ashfall Crossing",
  "system_directive": "You simulate a frontier trade town under volcanic ash. Track injuries, reputation, and scarce supplies. Death is permanent. Grounded, sensory prose. No purple magic clichés.",
  "narrator_style": "",
  "mechanics": true,
  "lore": true,
  "forbidden_words": [],
  "terminology": {
    "magic_system": "Ash-rites",
    "ultimate_move": "Rite of Unbinding"
  },
  "system_math": {
    "health_stat": "HP",
    "energy_stat": "Stamina",
    "base_max_health": 100,
    "base_max_energy": 100,
    "ability_tiers": [
      { "name": "Standard", "triggers": [""], "cost": 10, "cooldown": 0 }
    ],
    "trait_overrides": {}
  },
  "nce": {
    "enabled": true,
    "scan_depth": 6,
    "max_token_budget": 2800,
    "decay_rate": 0.65
  },
  "techniques": [],
  "items": [],
  "tracks": []
}
```

| Field | Purpose |
|-------|---------|
| `system_directive` | Narrator orders — what the world *is*, what to track, and how to write |
| `narrator_style` | Legacy; folded into `system_directive` |
| `mechanics` / `lore` | Gate techniques vs schema/lore injection |
| `system_math` | HP/energy stat names, tiers, trait overrides |
| `terminology` | Labels shown in prompts (magic system name, etc.) |
| `nce` | Lore retrieval budget; tune only if prompts feel bloated or lore is missing |
| `techniques` / `items` / `tracks` | ID allow-lists linking the library |

Empty arrays are fine until you add content.

---

## Step 2 - Lore (`world.json`)

Lore is a JSON object: **section key → text**. One topic per key helps NCE retrieval.

```json
{
  "intro_message": "Ash drifts over the crossing. The night bell hasn't rung yet.",
  "setting": "A fortified caravan hub on a dead volcano caldera.",
  "factions": "1. Ash Guild - tolls and rites.\n2. Free Companies - mercenary caravans.",
  "physics": "Ash-rites draw heat from ember-salt. Overuse causes ash-lung."
}
```

### Writing tips

- Put **names and keywords** players will type in the text (factions, places, magic terms).
- Use bullets or numbered rules, not one giant paragraph.
- `intro_message` is optional opening copy when a session starts.

### NCE index

On world save, the engine compiles `world.json` → `worlds/<id>/nce_index.json`. **Do not edit `nce_index.json` by hand.** After large lore edits, save the world in Studio or start a fresh deploy.

### What section text looks like

Each lore section is **plain prose** stored under a short id. Example shape (see [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md)):

- **Section id:** `physics`
- **Section text:** numbered rules and bullets - not nested JSON. Newlines (`\n`) are fine.

```text
1. ASH-RITE DYNAMICS:
- Ash-rites draw heat from ember-salt; illegal without a Guild license.
- Overuse causes ash-lung: coughing, reduced Stamina recovery.
```

On disk that becomes `"physics": "1. ASH-RITE DYNAMICS...\n- Ash-rites draw..."`. The engine does not want wiki markup or sub-objects inside a section - one string per topic.

`intro_message` is separate: one opening line for session start, edited in its own field (not mixed into lore sections).

### Studio: three ways to add lore

1. **Lore sections** (form) - add `setting`, `factions`, etc.; type prose per section → **Save world**.
2. **JSON** toggle - paste `{ "setting": "...", "factions": "..." }` → **Save lore JSON** (bulk import).
3. **World prose** + **Run Analyst** - paste your entire premise (wiki dump, notes, or prose). Analyst infers **every** Studio field: display name, system directive, narrator style, terminology labels, forbidden words, combat math (ability tiers), intro message, lore sections (`setting`, `factions`, `physics`, …), and character-schema suggestions - even when those details are only implied by tone. Review in **Analyst results**, edit on the right, then **Save world**.

---

## Step 3 - Techniques

### 3a. Define in the library

**Studio:** Techniques → **New** → id, name, description → Save.

**File:** add to `library/techniques.json`:

```json
{
  "ember-lance": {
    "id": "ember-lance",
    "name": "Ember Lance",
    "description": "Short-range ash-rite strike. Channels ember-salt along a blade. Piercing heat in a 2m line. Fails without ember-salt.",
    "cost": "15 Stamina",
    "requirements": "Ember-salt on person",
    "tags": ["offensive", "ash-rite"],
    "used_by": ["ashfall_crossing"]
  }
}
```

Use stable **kebab-case** ids. Descriptions should include words players type ("domain expansion", "ash-rite") so BM25 retrieval matches.

### 3b. Link to the world

```json
"techniques": ["ember-lance", "ash-veil"]
```

Optional world-only patch in `worlds/ashfall_crossing/techniques.json`:

```json
{
  "ember-lance": {
    "description": "In Ashfall, Ember Lance requires Guild-licensed ember-salt."
  }
}
```

### 3c. Grant to characters

```json
"base_techniques": ["ember-lance"],
"state": {
  "unlocked_techniques": ["ash-veil"]
}
```

---

## Step 4 - Items

**Studio:** Items → create → optional icon upload.

**File:** `library/items.json`:

```json
{
  "ember-salt-vial": {
    "id": "ember-salt-vial",
    "name": "Ember-salt vial",
    "description": "Refined volcanic salt; fuel for ash-rites.",
    "prompt_blurb": "Glass vial of glowing red salt.",
    "slot": "consumable",
    "stackable": true,
    "default_qty": 1,
    "tags": ["reagent"],
    "used_by": ["ashfall_crossing"]
  }
}
```

Link in config: `"items": ["ember-salt-vial"]`.

On a character:

```json
"inventory": [{ "id": "ember-salt-vial", "qty": 2 }]
```

**Gear lock:** if they carry it in play, list it in **inventory** and **appearance**. Narration is instructed not to invent gear outside those lists.

---

## Step 5 - Characters

### 5a. Library card

**Studio:** Characters → **Standalone** → **New** or **Import** (SillyTavern `.json` / PNG card).

**File:** `library/characters/ren_kade.json`:

```json
{
  "name": "Ren Kade",
  "type": "character",
  "appearance": "Ash-stained coat, brass gate badge, short blade at hip.",
  "personality": "Cynical, observant, loyal to contracts. Trusts ledgers over speeches.",
  "speech_style": "Dry, clipped.",
  "combat_behavior": "Fights defensively until ally threatened; then closes with blade.",
  "goals": ["Collect overdue Guild tolls"],
  "enemies": ["Rootbound saboteurs"],
  "base_techniques": ["ember-lance"],
  "inventory": [{ "id": "ember-salt-vial", "qty": 1 }],
  "state": {
    "form": "base",
    "conditions": [],
    "unlocked_techniques": [],
    "relationships": { "Mika Tanaka": "Ally (cautious)" }
  },
  "first_message": "You're blocking the gate, {{user}}. State your business.",
  "mes_example": "{{char}}: \"Tolls are due at dusk.\"\n{{user}}: \"I'm not a merchant.\"\n{{char}}: \"Then you're late.\""
}
```

| Field | Used for |
|-------|----------|
| `appearance` | Gear lock + visual prompts |
| `speech_style` / `mes_example` | Voice (most important for dialogue quality) |
| `combat_behavior` | NPC intent in fights |
| `base_techniques` | Innate kit (library IDs) |
| `inventory` | Carried items |
| `state.relationships` | Stance toward other names in scene |
| `first_message` | Session opener only |
| `mes_example` | Ongoing voice reference every turn |

**Portraits:** upload in Studio → `library/portraits/<id>.png`. Leave `portrait` empty in JSON when using Studio upload. Do not use external placeholder URLs; they fail offline and are stripped at runtime.

### 5b. Personas (player)

```json
{
  "name": "Alex Mercer",
  "type": "persona",
  "personality": "Curious, reckless when cornered.",
  "speech_style": "Informal.",
  "first_message": "\"So this is the crossing.\"",
  "mes_example": "{{user}}: \"Who runs this place?\""
}
```

Personas stay in the library; they are **not** linked into world cast. Pick them at **Deploy** as “you”.

---

## Step 6 - Link cast into the world

**Studio:** World → **Characters in this world** → **Link library character…**

**File:** `worlds/ashfall_crossing/characters/ren_kade.json`:

```json
{ "_link": true }
```

Engine merges the full card from `library/characters/ren_kade.json`.

### World fork

Copy the full character JSON into the world file and add `"is_override": true`. Library base unchanged; only this world sees the fork.

---

## Step 7 - Optional extras

| Feature | Where |
|---------|--------|
| Cover | Studio or `worlds/<id>/cover/` |
| BGM | `library/tracks/` + `config.tracks` ids |
| Hard rules | `worlds/<id>/hard_rules.json` (Studio → Hard rules) or character Rules API |
| Narrator voice | `config.json` `system_directive` / `narrator_style`; character `speech_style` + `mes_example` |
| Per-world embeddings | `config.rag` (overrides Settings → Embeddings) |

### Hard rules

Hard rules are **always-on constraints** checked before narration. Lore belongs in `world.json`; enforceable constraints belong in `hard_rules.json` (not lore sections).

| Good rule | Bad rule |
|-----------|----------|
| "Characters cannot fly without a technique that grants flight." | "The world feels realistic." |
| "NPCs cannot read minds unless a technique is active." | "Magic is dangerous." (not testable) |

**File:** `worlds/<id>/hard_rules.json` — Studio World editor → **Hard rules** (form or JSON). Save syncs into SQLite for trigger compile. **Character rules** stay on the character card Rules panel.

**Effect:** A proven violation can block narration, and the check shows in **Diagnostics**. Unproven rules still go to the narrator. If you have no rules, that check has nothing to fire.

### Structured locations (`locations.json`)

Optional spatial metadata for multi-room scenes. Define discrete rooms/areas so players can `/location "Room Name"` to track scene context.

**File:** `worlds/<id>/locations.json`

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

The narrator reads the description of the place the scene is in, every turn. Four optional keys add to it:

| Key | What it is | When the narrator sees it |
|-----|------------|---------------------------|
| `held_by` | A faction or a person | Always |
| `house_rules` | What is allowed there | Always |
| `after_dark` | What changes at night | Evening and night only |
| `leads_to` | Ways out: `[{ "to": "Ember Market", "how": "ten minutes down the ramp" }]` | Always, from both ends |

A room without its own uses the ones of the place around it. If the story changes a place, the story wins over what is written here. Put anything hidden about a place in Secrets.

**Studio:** World editor → **Locations**. Click into a place to see all of its fields.

**Runtime:** `/location "Kitchen"` sets `location.current` attribute in memory. Characters' location data persists across turns.

Use for dungeons, mansions, towns, or any multi-room setting. Locations are **not** NCE-indexed; they are spatial state, not searchable lore.

### A worked example: Ashfall Crossing

The sample world uses all of this together. Open it in Studio to see how the parts connect, but its **Secrets** give the plot away.

- One public event, a convoy robbed on the rim, that every group wants explained.
- Four **factions** that need each other and disagree about it.
- Twelve **places** with holders, rules, a night side, and routes between them.
- Eleven **secrets**, each a piece of the answer held by one or two people. One is a false trail. None has a `reveal` rule.
- One **storyline**: the company was not paid for the convoy, and it will not wait forever.

An app update never adds people, factions, secrets or storylines to a copy you already have. To get the new version in the desktop app, delete the world and restart. Export it first if you changed anything.

### Factions (`factions.json`)

Optional groups that characters belong to. Studio: World editor → **Factions**.

**File:** `worlds/<id>/factions.json`

```json
{
  "factions": [
    {
      "id": "ash_guild",
      "name": "Ash Guild",
      "description": "Runs the tolls and sells licenses.",
      "goals": "Keep every road through the crossing under its seal.",
      "members": ["Guild Officer Kesh", "{{user}}"],
      "allies": [],
      "enemies": ["Cinder Church"]
    }
  ]
}
```

- **Members** are character names or ids. `{{user}}` is whoever the player is.
- **Allies** and **enemies** are other factions, and do not have to be mutual. If only one side lists the other, the narrator is told that it is one-sided.
- **What the narrator sees:** the factions of people in the scene. A faction that is only mentioned gets one reference line.
- **Secrets for a whole faction:** put the faction's name in a secret's `audiences` and every member knows it. Everything in this file is told openly, so hidden plans belong in Secrets.
- A character with the same name as a faction wins: a secret for that name goes to the character only. The world check in Studio warns about this, and about names that do not exist.

A faction never brings anyone into a scene. The `factions` lore section in `world.json` still works for history and background.

### Storylines (`storylines.json`)

Optional trouble that builds up with or without the player. Studio: World editor → **Storylines**.

**File:** `worlds/<id>/storylines.json`

```json
{
  "storylines": [
    {
      "id": "unpaid_convoy",
      "title": "The unpaid convoy",
      "about": "The company lost a convoy and the Guild will not pay the fee.",
      "who": ["Free Companies"],
      "against": ["Ash Guild"],
      "places": ["Crossing Gate"],
      "stages": [
        { "happens": "The Guild puts off the claim again.", "signs": "" },
        { "happens": "Company guards refuse Guild work.", "signs": "Caravans wait for an escort that does not come." }
      ],
      "endings": ["The Guild pays to get the road open."],
      "starts": 3,
      "days": 3
    }
  ]
}
```

- **Stages** are Quiet, Signs, Open and Breaking point, in that order. **happens** is what is going on, **signs** is what somebody nearby could notice. Leave a stage out or empty and it is written during play.
- **Title** and **signs** can reach the player early, so keep who and what is behind it in **about**. The narrator gets `about` only for people in the scene who are in `who`, themselves or through their faction.
- **who** drives it. When they get on with their own goals it tends to get worse. **against** is whoever tries to stop them.
- **places** decide where the signs show. Further away the narrator gets them as something heard.
- **endings** are ideas for how it could end without the player. The model takes one that fits what happened, or finds another. Nobody with a name dies out of sight.
- **starts** is the number of story days before it begins by itself, or `"hand"` when only the player starts it. **days** is the time between moves; without it, the number in Settings → Tuning counts.
- A chat keeps the version it began with. Changes reach chats that have not started it yet.

A storyline never brings anyone into a scene.

### Starting scenarios (`scenarios.json`)

Optional opening presets players can pick from when deploying a world.

**File:** `worlds/<id>/scenarios.json`

```json
[
  {
    "title": "First Contact",
    "first_message": "You receive a mysterious message on an encrypted channel. The secure line crackles to life.",
    "context": "The channel is real. Keep the sender unnamed until the player asks."
  },
  {
    "title": "Betrayal",
    "first_message": "An ally has disappeared. Factions are closing in.",
    "context": "Three days — that is how long Mika has been gone. Treat absences as unresolved.",
    "location": "Crossing Gate",
    "characters": ["Guild Officer Kesh"]
  }
]
```

**Studio:** World editor → **Scenarios** panel. Fields: title, characters, location, first message (player panel), context (narrator oil). Character Studio has the same section without cast.

**Deploy usage:** Scenario picker when presets exist. `first_message` → visible `world_intro`; `context` → sticky oil until the first history epoch compact. No pick keeps `world.json` `intro_message`.

---

## Step 8 - Load into ElephantTavern & playtest

### Deploy: roster vs opening scene

| Concept | Meaning |
|---------|---------|
| **World cast** | Everyone linked under `worlds/<id>/characters/` - available to spawn and reference |
| **Deploy roster** | NPCs you tick in the deploy wizard - who can appear in this run |
| **Opening scene** | Who starts **in scene** at turn 0 (subset of roster) |
| **Persona instance** | Your library persona (mind) + per-world mechanics patch (`worlds/<id>/characters/<persona_id>.json`) |
| **World character PC** | Deploy → **World character** — play a cast member directly; they are excluded from the NPC list |

`/spawn "Name"` only works for names on the **roster**. Gear and HP live in session state after launch, not in the JSON files alone.

### Before first play (recommended)

1. Studio → World → **Your personas in this world** → pick a library persona (add as many as you like).
2. Click **Edit** (pencil) → **CharacterEditor** opens with **Editing context** locked to this world → set techniques, inventory, vitals, world fields, goals → **Save** (split-save: mind → library, mechanics → world patch).
3. Or Home → world card → **Set up character** → same CharacterEditor flow before deploy.

### After Studio saves

1. **Home** → world appears on the shelf (needs valid `config.json` in `worlds/<slug>/`).
2. **Deploy** → **Your persona** or **World character** (play as a cast NPC — they are excluded from the NPC list), optional scene NPCs, systems toggles → **Launch**.

### After hand-editing JSON

1. Ensure UTF-8, valid JSON (no trailing commas).
2. **New deploy** or park → load so `StateManager` reads disk.
3. Active sessions may need **Studio save** once to set `studio_dirty`, or restart the session.

### Quick verification

| Check | How |
|-------|-----|
| Lore injects | Mention a faction → **Diagnostics** → prompt blocks |
| Techniques | Type a technique keyword → retrieval in diagnostics |
| Inventory | `/inv` or `/give "Ren Kade" "ember-salt-vial"` |
| HP | `/damage 10 Ren` |
| Cast | Roster at deploy; `/spawn "Name"` for off-roster roster entries |

---

## Data shapes (quick reference)

### Minimal viable world (copy-paste starter)

Smallest playable setup: one world, one lore section, one technique, one NPC, one link.

**`worlds/demo/config.json`** - set `"techniques": ["basic-strike"]`, `"items": []`, `"mechanics": true`, `"lore": true`, plus `system_directive` / `system_math` (see Step 1).

**`worlds/demo/world.json`**

```json
{
  "setting": "A single-room tavern at the edge of a salt marsh.",
  "intro_message": "Lanterns sway. The door is still open."
}
```

**`library/techniques.json`** - add `"basic-strike"` with a plain description (what it is, how it works, effect, limits).

**`library/characters/innkeeper.json`** - name, appearance, speech_style, combat_behavior, `base_techniques: ["basic-strike"]`.

**`worlds/demo/characters/innkeeper.json`** - `{ "_link": true }`.

Restart or open Studio once so migrations run, then **Home → Deploy → demo**.

### Minimal folder layout

```
library/
  characters/
    ren_kade.json
    alex_mercer.json          # persona
  techniques.json
  items.json
  portraits/
    ren_kade.png

worlds/
  ashfall_crossing/
    config.json
    world.json
    locations.json            # optional: spatial nodes
    scenarios.json            # optional: opening presets
    nce_index.json            # auto-generated
    characters/
      ren_kade.json           # { "_link": true }
    cover/
      cover.jpg               # optional
```

### Stub vs override

| File | Meaning |
|------|---------|
| `{"_link": true}` | Use library card |
| Full JSON + `"is_override": true` | World fork |

---

## JSON-only authors (no file editor)

You do **not** need a file editor if you use Studio - but you need to know **which blob goes where**.

| Your JSON file | What it is | How to load it in Studio |
|----------------|------------|---------------------------|
| First object (`world_name`, `system_directive`, `system_math`, …) | `config.json` | World editor → **Paste config.json** → **Load into form** → **Save world** (or type into **Simulation** / **Combat math** fields) |
| Second object (`setting`, `factions`, `physics_and_combat`, …) | `world.json` | **Paste world.json** → **Load lore sections**, or **Lore sections** form, or **JSON** toggle → **Save world** |
| Character cards | `library/characters/<id>.json` | Studio → Characters → **Import** or form fields |
| Technique defs | `library/techniques.json` | Studio → Techniques → **New** |

Studio **World editor** now includes **Simulation** (directive, narrator, forbidden words, terminology), **Combat math** (when mechanics on), **NCE** (when lore on), and **Lore sections** (one form field per topic). You can author entirely in Studio without a file editor.

### Prose → full world (Analyst path)

If you have **prose**, not JSON:

1. **World prose** (left column, collapsible) - paste your entire premise.
2. **Run Analyst** - architect model returns a full package and **fills the form immediately**:
   - **Simulation** - `system_directive` (narrator orders; also folds `narrator_style`), `forbidden_words`, terminology labels (inferred from tone when not stated).
   - **Combat math** - stat names (`HP`, `Willpower`, …), base caps, **ability tiers** (triggers/cost/cooldown).
   - **Intro message**, **mechanics** / **lore** toggles, suggested **display name**.
   - **Lore sections** keyed as `setting`, `factions`, `physics`, `locations`, etc. (preset keys first; extra keys like `subspace` or `the_glow` when the text warrants it).
   - **Schema field suggestions** (field *definitions* for the world - merged into Character schema).
   - **Technique ideas** (names + blurbs - you still create them in Techniques / Forge).
3. **Analyst results** panel - preview what was inferred; edit anything on the right.
4. Click **Save world** (top right or **Save world to disk** in Analyst results).

**Schema values** (e.g. `ash_exposure: 3`) are **not** set by Analyst - define fields in **Character schema** (left), then fill per character under **World fields** on each character card.

**Techniques** from Analyst are suggestions only - create in the library, link under **Techniques** on the left.

---

## Studio field map (where each JSON key goes)

Use this when typing into Studio **by hand** instead of pasting whole JSON blocks.

### `config.json` (first JSON blob)

| JSON key | Studio location | Notes |
|----------|-----------------|-------|
| `world_name` | World editor → **Display name** | Saved with **Save world** |
| `system_directive` | World editor → **Simulation** → Narrator orders | Also absorbs legacy `narrator_style` |
| `narrator_style` | *(legacy)* | Leave empty; Studio joins it into narrator orders on load |
| `mechanics` | World editor → **Mechanics layer** checkbox | |
| `lore` | Always on; leave lore sections empty if unused | |
| `forbidden_words` | World editor → **Simulation** → Forbidden words | One phrase per line |
| `terminology.magic_system` | **Simulation** → Magic label | |
| `terminology.ultimate_move` | **Simulation** → Ultimate label | |
| `terminology.energy` | **Simulation** → Energy label | e.g. `Willpower` |
| `system_math` | **Combat math** section | HP/energy names, bases, ability tiers |
| `nce` | **Lore retrieval (NCE)** section | When lore layer on |
| `character_schema` | World editor → **Character schema** | Must be an **array of rows**, not a JSON object (see below) |
| `techniques` | World editor → **Techniques** → link from library | IDs only |
| `items` | World editor → **Items** → link | IDs only |
| `tracks` | World editor → **Tracks** → link | IDs only |

### `character_schema` format

Studio expects **rows**, not a flat object:

```json
// Wrong (object)
{ "level": "number", "band_affiliation": "string" }

// Right (array - what Schema editor saves)
[
  { "name": "level", "type": "number", "values": [] },
  { "name": "band_affiliation", "type": "text", "values": [] },
  { "name": "rating", "type": "text", "values": [] }
]
```

After saving schema, fill values per character under **World fields** on each character card.

### `world.json` (second JSON blob - lore)

| JSON key | Studio location |
|----------|-----------------|
| `intro_message` | World editor → **Intro message** textarea |
| `setting`, `factions`, `physics_and_combat`, `subspace`, … | **Lore sections** - one row per key + prose, **or** **JSON** toggle for bulk paste |

### Hard rules vs lore text

| Content | Where |
|---------|--------|
| Setting truth (`setting`, `factions`, …) | `world.json` / Lore sections |
| Enforceable constraints (“cannot fly without…”) | `hard_rules.json` / World editor → **Hard rules** |

Your `forbidden_words` in config are narrator **style bans**; hard rules are **logic checks**. Max 300 characters per rule. Pack save syncs into SQLite so trigger compile still works.

---

## Worked example: Ashfall Crossing

The shipped demo is `worlds/ashfall_crossing/`. Copy that folder's shape when you want a second world.

1. **Studio → Worlds → New** — id `ash_road`, display name `Ash Road` → Create.
2. **Simulation** — paste narrator orders (`system_directive`). Leave mechanics and lore on.
3. **Combat math** — HP / Stamina, bases 100. Link library techniques such as Ember Lance.
4. **Lore sections** — setting, factions, and the places people actually work.
5. **Save world**, link characters, then Deploy.

---

## Studio vs JSON files

| Task | Studio | Hand-edited JSON |
|------|--------|------------------|
| First world / character | ✓ Recommended | Possible |
| Bulk rename many NPCs | Awkward | Find-replace in `library/characters/` |
| Large lore paste | World editor + Analyst | Edit `world.json` |
| Portrait upload | ✓ | Drop in `library/portraits/` |
| SillyTavern import | Character import modal | - |

Studio bulk edit is **JSON only** (matches files on disk). No YAML in the author UI.

---

## Common mistakes

| Mistake | Fix |
|---------|-----|
| Technique on character but not in `config.techniques` | Add id to world config |
| Item in `appearance` but not `inventory` | Align both |
| Renamed character id without renaming file | Id = filename stem |
| Lore never appears | Save world to recompile NCE; use player keywords |
| World missing on Home | `config.json` exists; folder name = slug |
| Broken portraits | Upload in Studio; avoid dead CDN placeholders |
| World play vs Character DM | Same engine; DM is a one-character sandbox (occupancy off, memory isolated to that chat) |

### Locals and occupancy (world play)

| Field | Purpose |
|-------|---------|
| `home_location` | Where they live; structured location name. When you enter that **site**, the narrator is told they can be met there, and decides whether they are in |
| `work_location` | Where they work; same belonging rule as home (any of home/work/location can match) |
| `location` | Optional primary anchor; same belonging rule (restore on drop uses first non-empty: location → work → home) |
| `encounter_chance` | Optional 0–1; default 1 (the narrator hears about them on every visit). Lower values skip some visits |
| `encounter_priority` | Optional integer; who comes first when `encounter_max_arrivals` caps how many the narrator hears about |

Session **Systems → Encounters** must be on. Scene roster = who is **here**; travel updates the **player** location only unless analyst moves others.

---

## Ship checklist

- [ ] `config.json`: directive, narrator style, math, linked technique/item ids
- [ ] `world.json`: topical lore keys (+ optional `intro_message`)
- [ ] At least one library character with appearance, speech, combat (if mechanics on)
- [ ] Cast linked under `worlds/<id>/characters/`
- [ ] Techniques granted with matching library + config ids
- [ ] Deploy playtest: normal turn, `/inv`, lore keyword, diagnostics reviewed

---

### How data flows into a turn

```mermaid
flowchart LR
  subgraph disk [On disk]
    config[config.json]
    lore[world.json]
    libChar[library/characters]
    libTech[library/techniques.json]
    worldCast[worlds/id/characters]
  end
  subgraph runtime [At play]
    sm[StateManager]
    prompt[build_prompt]
    turn[TurnPipeline]
  end
  config --> sm
  lore --> sm
  libChar --> worldCast --> sm
  libTech --> sm
  sm --> prompt --> turn
```

- **Lore** → NCE retrieval when keywords match player input.
- **Techniques** → Lane M when names/keywords appear in the turn.
- **Characters** → profile blocks (appearance, speech, inventory, relationships).
- **config** → math, tone, allow-lists, UI resource bars.

---

*Quality / converters: [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md). Playing: [USER_GUIDE.md](./USER_GUIDE.md). Bundle layout: [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md).*
