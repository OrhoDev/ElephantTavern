# The perfect world — full data exemplar

**Audience:** Authors who want a **publishable reference** for what a fully wired ElephantTavern world looks like when every meaningful field is filled and lore is **optimized for NCE retrieval**.

**Companion docs:** [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md) (folder layout + minimal shapes) · [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) (how to build) · [DATA_GUIDE.md](./DATA_GUIDE.md) (field glossary)

---

## What “perfect” means here

**Perfect ≠ maximum word count.** It means:

1. **Every layer the engine can consume has real data** — config, lore, cast, techniques, items, optional banks.
2. **Lore is structured for NCE** — always-on premise, topical sections, entity triggers where names matter.
3. **IDs line up** — `config.techniques` ↔ library ↔ character grants ↔ world patches.
4. **No duplicate canon** — each fact lives in one authoritative place.
5. **Prompt budget is intentional** — dense prose, bullets, keywords; not a 40k-word wiki in one key.

**Play defaults vs this guide:** Normal sessions use relaxed engine budgets (`off` preset, higher NCE cap). Ashfall Crossing uses `moderate` + tuned NCE as a **reference** for authors who want explicit retrieval tuning — not what casual players need.

Use this guide as a **template to copy and replace**, not prose to paste into your setting unchanged.

---

## Importing via Studio (wiki → JSON workflow)

Every editable section has a **JSON** button in its header. Same label everywhere; the panel title tells you which file you are pasting.

| Data | Where in Studio |
|------|-----------------|
| Full multi-file blob | API `POST /api/studio/world/bundle-import` (no Studio button yet) |
| `config.json` | **config.json** button under Run Architect, or **Simulation** → JSON → Form |
| `world.json` lore | **world.json** button under Run Architect, or **Lore sections** → JSON → Form → **Save world** |
| `world_lore.json` | **Entity triggers** → JSON (saves immediately) |
| `examples.json` | **Narrator examples** → JSON (saves immediately) |
| `character_schema` | **Character schema** → JSON |
| Technique/item **patches** | World → **Techniques** / **Items** → JSON → sparse override object |
| Technique/item **full catalog** | World → **Techniques** / **Items** → JSON → array or keyed library object (auto-import + link), **or** Technique / Item **library** → JSON |
| Characters | **Characters** library → JSON, or Character editor head → **JSON** toggle |
| Character list filter | **Characters** sidebar → search + world scope dropdown (grouped by world when scope = All) |
| Entire world folder | World head → **Import** `.etw` zip |

**Lazy JSON workflow (recommended):** create **library** entries first (characters, techniques, items via their library editors or JSON), then open the world and **link** IDs in `config.json` / cast. World JSON for techniques/items accepts **either** patches **or** full definitions (see [DATA_GUIDE.md §6](./DATA_GUIDE.md)).

**Not in Studio UI:** `dialogue_exchanges.jsonl` — legacy ensemble bank (see below). Paste via **full bundle** if you still use it.

**Full bundle shape** (what to ask your AI for):

```json
{
  "config": { },
  "world": { "setting": "...", "factions": "..." },
  "world_lore": { "entries": [] },
  "examples": { },
  "characters": { "hero_id": { } },
  "technique_patches": { },
  "item_patches": { }
}
```

After form-based imports, click **Save world**. Entity triggers and narrator examples save on **Apply**.

---

## Exemplar world: Ashfall Crossing

A compact frontier town under volcanic ash — enough moving parts to exercise mechanics, lore, factions, and retrieval without franchise baggage.

**Slug:** `ashfall_crossing`  
**Display name:** Ashfall Crossing

**On disk:** A live copy of this exemplar lives at `worlds/ashfall_crossing/` (library cards under `library/characters/`, catalog entries in `library/techniques.json` and `library/items.json`). Re-seed with `python scripts/seed_ashfall_crossing.py` if you need a clean reset.

---

## NCE optimization (read this first)

The Narrative Context Engine compiles `world.json` (+ optional `world_lore.json`) into `nce_index.json`. At play:

| Mechanism | What authors should do |
|-----------|-------------------------|
| **Constants** | Only `setting` and `description` are **always-on**. Put your premise in `setting`, not `setting_town`. |
| **Topical sections** | One topic per key (`factions`, `physics`, `locations`). Prefer **numbered lists** with proper nouns inside the text. |
| **Section activation** | Non-constant sections gate on their **section id phrase** in recent chat (e.g. “factions”, “ember market” won’t fire “factions” unless that phrase appears). Put cross-links in `setting` so graph edges form between entries. |
| **Entity activation** | For **character/place names** (Ramona, Todd, Honest Ed’s), add `world_lore.json` entries with explicit `keys: ["Ramona Flowers", "Ramona"]`. |
| **Chunk budget** | `nce.max_token_budget` caps injected lore per turn. Short sections retrieve more reliably than one megasection. |
| **Salience** | Active lore **decays** across turns (`decay_rate`). Don’t repeat the same fact in five keys — it fights for budget. |
| **intro_message** | Session opener only — **not** indexed for NCE. Keep it punchy; put world truth in `setting`. |

**Scott Pilgrim–style split** (`faction_league_of_evil_exes`, …): valid on disk, but the engine and DATA_GUIDE both prefer **one `factions` section** unless each block is very long. Use `world_lore.json` for name-level triggers instead.

---

## 1. `config.json` — full simulation shell

Every block below is intentional. Omit blocks you don’t need (e.g. `tracks: []` if no BGM).

```json
{
  "world_name": "Ashfall Crossing",

  "system_directive": "You simulate Ashfall Crossing: a trade town on a dead caldera where ash-rites, Guild tolls, and scarcity decide who lives. Track HP, Stamina, injuries, reputation, inventory, and permanent death. The model narrates; the database is law.",

  "narrator_style": "Grounded, sensory prose. Ash taste, metal smell, cracked stone. Under threat: short clauses. In downtime: one concrete detail per beat. No purple magic clichés.",

  "mechanics": true,
  "lore": true,

  "forbidden_words": [
    "the air shimmers",
    "a chill runs down",
    "little did they know",
    "orb gaze"
  ],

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
      {
        "name": "Rite of Unbinding",
        "triggers": ["rite of unbinding", "unbinding", "ultimate rite"],
        "cost": 45,
        "cooldown": 4
      },
      {
        "name": "Ash-rite",
        "triggers": ["ash-rite", "ember", "rite"],
        "cost": 15,
        "cooldown": 1
      },
      {
        "name": "Standard",
        "triggers": [""],
        "cost": 8,
        "cooldown": 0
      }
    ],
    "trait_overrides": {
      "ash-lung": { "stamina_regen_mult": 0.5 }
    }
  },

  "ui_config": {
    "resources": [
      { "key": "hp", "display": "HP", "color": "#c44", "max_key": "max_hp" },
      { "key": "energy", "display": "Stamina", "color": "#84f", "max_key": "max_energy" }
    ],
    "show_cooldowns": true,
    "show_status_effects": true,
    "show_turn_counter": true
  },

  "system_runtime": {
    "post_narration_checks": {
      "enabled": true,
      "weapon_proximity_chars": 160
    },
    "token_economy": "moderate"
  },

  "nce": {
    "enabled": true,
    "scan_depth": 6,
    "max_token_budget": 1400,
    "decay_rate": 0.6,
    "min_salience": 0.12,
    "max_graph_depth": 1,
    "max_chunks_per_entry": 2,
    "match_whole_words": false
  },

  "rag": {
    "embedding_provider": "auto",
    "embedding_model": "nomic-embed-text",
    "embedding_dimensions": 768
  },

  "character_schema": [
    { "name": "guild_standing", "type": "enum", "values": ["none", "provisional", "member", "officer", "exile"] },
    { "name": "ash_exposure", "type": "number", "values": [] },
    { "name": "caravan_role", "type": "text", "values": [] }
  ],

  "techniques": [
    "ember-lance",
    "ash-veil",
    "rite-of-unbinding",
    "caldera-sprint"
  ],

  "items": [
    "ember-salt-vial",
    "guild-toll-chit",
    "ash-filter-mask"
  ],

  "tracks": []
}
```

> **Note:** The on-disk reference world uses `"tracks": []` (no bundled BGM). Add a library track id when you upload audio — see §10.

| Field group | Why it’s in a “perfect” world |
|-------------|-------------------------------|
| `system_directive` | Every turn’s narrator orders (contract + voice). `narrator_style` is legacy and folded in. |
| `forbidden_words` | Style bans (not hard rules) |
| `system_math` + `ui_config` | Slash commands + HUD labels match prompts |
| `nce` | Tuned after defaults — slightly deeper scan for keyword-rich setting |
| `rag` | Session memory embeddings when memory is on in Deploy |
| `character_schema` | Per-character **world identity** fields on the character card |
| `techniques` / `items` / `tracks` | Allow-lists — must match library ids exactly |

**Hard rules** (referee, always-on constraints) are **not** in `config.json`. Add in Studio → World → **Hard rules** (stored in SQLite `rules` table, scope `world`).

Example hard-rule lines to add in Studio:

- Never speak dialog or actions for the player character.
- Characters cannot fly without a technique that explicitly grants flight.
- Ash-rites require ember-salt on person or in inventory.

---

## 2. `world.json` — lore optimized for NCE

Plain strings only. Cross-reference names in `setting` so graph edges link sections.

```json
{
  "intro_message": "Ash drifts over the crossing. The night bell hasn't rung yet, and someone is already arguing about tolls at the gate.",

  "setting": "Ashfall Crossing is a fortified caravan hub on a dead volcano caldera. Trade runs on ember-salt, Guild script, and reputation. Winters are ash-gray; ash-lung shortens lives. The Ash Guild controls tolls and ash-rites licensing. Free Companies run mercenary caravans. The Cinder Church denies ash-lung exists. Death is permanent unless a recorded save point is used (rare). Key places: the Crossing Gate, Ember Market, Caldera Rim.",

  "factions": "1. Ash Guild — tolls, ash-rite licenses, Guild script. Officers wear gray sashes; exile is worse than death.\n2. Free Companies — mercenary caravans; coin over oaths; often camp outside the wall.\n3. Cinder Church — miracle workers; preach that ash-lung is weakness of faith; tense with the Guild.",

  "locations": "1. Crossing Gate — toll booths, Guild scribes, lineups at dawn.\n2. Ember Market — open-air stalls; ember-salt sold by the pinch; pickpockets in ash fog.\n3. Caldera Rim — unstable trails; ambush common; wind strips filters.\n4. Cinder Chapel — incense masks ash; Church healers work for donations.",

  "physics": "1. Ash-rites draw heat from ember-salt; illegal without Guild license.\n2. Overuse causes ash-lung — coughing, reduced Stamina recovery.\n3. Rite of Unbinding is the ultimate ash-rite; burns all Stamina and requires a full vial.\n4. Save points exist at Guild stations; record body and mind state once per week per person.",

  "economy": "Scarcity is real: food, salt, medicine tracked. Barter common. Guild script valid at tolls only. Free Companies pay in coin. Ember-salt price spikes after rim ambushes.",

  "items_and_inventory": "Tracked items: ember-salt vials, ash-filter masks, Guild toll chits. Gear in narration must match appearance and /inv. Contraband ash-rite components confiscated at the Gate."
}
```

**NCE notes:**

- `setting` is **always injected** — pack premise + names of factions/places here.
- `intro_message` is **not** in the NCE index — session UI only.
- Avoid duplicating full faction prose in `setting` *and* `factions`; `setting` names them, `factions` details them.

---

## 3. `world_lore.json` — entity-level NCE triggers

Use when players will say **proper nouns** that won’t match section ids. Lorebook shape:

```json
{
  "entries": [
    {
      "id": "lore:crossing_gate",
      "keys": ["crossing gate", "the gate", "toll gate"],
      "comment": "Crossing Gate",
      "content": "The Crossing Gate is the only legal entry to Ashfall Crossing. Ash Guild scribes record names, collect tolls in script or coin, and confiscate unlicensed ember-salt. Lines form before dawn; arguments are common.",
      "constant": false,
      "insertion_order": 120
    },
    {
      "id": "lore:ember_market",
      "keys": ["ember market", "market", "ember market stall"],
      "comment": "Ember Market",
      "content": "Open-air stalls under ash-fog. Ember-salt is sold by the pinch; quality varies. Pickpockets target caravan guards. Guild officers patrol at noon.",
      "constant": false,
      "insertion_order": 120
    },
    {
      "id": "lore:ash_guild",
      "keys": ["ash guild", "guild officer", "guild script"],
      "comment": "Ash Guild",
      "content": "Controls tolls and ash-rite licensing. Gray sashes mark officers. Exile strips license and reputation. The Guild denies Church miracles publicly.",
      "constant": false,
      "insertion_order": 110,
      "group": "factions"
    },
    {
      "id": "lore:ash_lung",
      "keys": ["ash-lung", "ash lung", "coughing ash"],
      "comment": "Ash-lung",
      "content": "Chronic condition from ash-rite overuse or rim exposure. Coughing, reduced Stamina recovery. Cinder Church claims it is faithlessness; medics stock filters and tonics.",
      "constant": false,
      "insertion_order": 100
    }
  ]
}
```

| Field | Purpose |
|-------|---------|
| `keys` | **Player-typed triggers** — the main reason to use this file |
| `group` | Inclusion group — only highest `insertion_order` wins per group when multiple match |
| `constant` | `true` = always eligible (use sparingly) |
| `insertion_order` | Tie-break within a group |

Recompile: **Save world** in Studio after editing.

---

## 4. `examples.json` — narrator tier few-shots

Shipped by default on world create; tune when prose drifts. **Narration-only** (`<narration>`) — no `<analysis>` blocks.

```json
{
  "downtime": {
    "input": "The player asks about ember-salt prices at the market.",
    "output": "<narration>\nThe stallkeeper weighs a pinch on a brass scale. \"Guild rate today,\" she says, not looking up. Ash grit crunches under your boots.\n</narration>"
  },
  "tier1": {
    "input": "A Guild officer challenges the player's papers at the Crossing Gate.",
    "output": "<narration>\nThe officer's gray sash is stained at the hem. He taps your toll chit twice against the ledger before waving you through — without a word.\n</narration>"
  },
  "tier2": {
    "input": "A Free Company scout triggers an ambush on the Caldera Rim.",
    "output": "<narration>\nStone skids underfoot. The scout raises a hand — three figures detach from the ash fog, blades already low.\n</narration>"
  },
  "tier3": {
    "input": "The player unleashes the Rite of Unbinding during a boss confrontation.",
    "output": "<narration>\nThe vial shatters. Heat tears outward in a single white line — the rim wind dies for half a breath, and the ash falls straight down.\n</narration>"
  }
}
```

---

## 5. `dialogue_exchanges.jsonl` — ensemble chemistry (legacy / optional)

> **Studio:** no dedicated editor. Most worlds skip this — per-character **Example dialogue** (`mes_example`) is the main voice path. Use **full bundle** import only if you maintain a multi-character exchange bank.

One JSON object per line. **Style reference only** — not plot canon.

```jsonl
{"id":"gate_bribe","participants":["mira_ashford","guild_officer_kesh"],"participant_mode":"exact","state":"downtime","tier":"any","lines":[{"speaker":"guild_officer_kesh","text":"Papers."},{"speaker":"mira_ashford","text":"And a little courtesy."},{"speaker":"guild_officer_kesh","text":"Courtesy doesn't pay tolls."},{"speaker":"mira_ashford","text":"Neither does ash in your tea."}]}
{"id":"market_haggle","participants":["mira_ashford","ren_carver"],"participant_mode":"subset","state":"downtime","tier":"tier1","lines":[{"speaker":"ren_carver","text":"That's Guild price, not mine."},{"speaker":"mira_ashford","text":"Then weigh it again."},{"speaker":"ren_carver","text":"You're costing me customers."}]}
```

Participant ids must match character **file stems** (`mira_ashford`, not display name only).

---

## 6. `universe.json` — cross-session continuity (optional)

```json
{
  "created_at": "2026-06-10T12:00:00",
  "updated_at": "2026-06-10T12:00:00",
  "global_events": [
    {
      "timestamp": "2026-06-10T11:30:00",
      "description": "Rim ambush — ember-salt convoy lost",
      "session_id": "ashfall_crossing_convoy_20260610"
    }
  ],
  "character_overrides": {},
  "relationship_updates": {},
  "dead_characters": [],
  "flags": {
    "market_ember_salt_spike": true
  }
}
```

Populated by play (`/dead`, analyst, progression sync) — starting empty is fine; this shows a **lived-in** world.

---

## 7. Library techniques (global definitions)

`library/techniques.json` — add entries, then list ids in `config.techniques`.

```json
{
  "ember-lance": {
    "id": "ember-lance",
    "name": "Ember Lance",
    "description": "ROOT. Short-range ash-rite strike. MECHANISM: Channels ember-salt along a blade or rod. OUTPUT: Piercing heat in a 2m line; ignites cloth. LIMITATION: 15 Stamina; requires ember-salt on person; unlicensed use is a Guild crime.",
    "cost": "15 Stamina",
    "requirements": "Ember-salt on person; Guild license in Ashfall",
    "tags": ["offensive", "ash-rite"],
    "used_by": ["ashfall_crossing"]
  },
  "ash-veil": {
    "id": "ash-veil",
    "name": "Ash Veil",
    "description": "ROOT. Defensive ash-rite shroud. MECHANISM: Suspends fine ash in a radius. OUTPUT: Obscures sight and muffles sound for one turn. LIMITATION: 10 Stamina; fails in high wind.",
    "cost": "10 Stamina",
    "requirements": "Ember-salt pinch",
    "tags": ["defensive", "ash-rite"],
    "used_by": ["ashfall_crossing"]
  },
  "rite-of-unbinding": {
    "id": "rite-of-unbinding",
    "name": "Rite of Unbinding",
    "description": "ROOT. Ultimate ash-rite. MECHANISM: Burns a full ember-salt vial at once. OUTPUT: Single devastating heat line; shatters unwarded stone. LIMITATION: 45 Stamina; 4-turn cooldown; illegal without Guild witness.",
    "cost": "45 Stamina",
    "requirements": "Full ember-salt vial",
    "tags": ["ultimate", "ash-rite"],
    "used_by": ["ashfall_crossing"]
  },
  "caldera-sprint": {
    "id": "caldera-sprint",
    "name": "Caldera Sprint",
    "description": "ROOT. Rim runner's burst. MECHANISM: Low ash-rite boost to legs. OUTPUT: Rapid reposition across broken ground. LIMITATION: 8 Stamina; slip risk on wet ash.",
    "cost": "8 Stamina",
    "requirements": "",
    "tags": ["movement"],
    "used_by": ["ashfall_crossing"]
  }
}
```

### World patch — `worlds/ashfall_crossing/techniques.json`

Only overrides:

```json
{
  "ember-lance": {
    "description": "In Ashfall Crossing, Ember Lance without a visible Guild license triggers arrest at the Gate."
  }
}
```

---

## 8. Library items

```json
{
  "ember-salt-vial": {
    "id": "ember-salt-vial",
    "name": "Ember-salt vial",
    "description": "Glass vial of ember-salt; fuel for ash-rites.",
    "prompt_blurb": "ember-salt vial",
    "tags": ["consumable", "ash-rite"],
    "slot": "belt",
    "effects": "Powers one ash-rite technique",
    "stackable": true,
    "default_qty": 1,
    "used_by": ["ashfall_crossing"]
  },
  "guild-toll-chit": {
    "id": "guild-toll-chit",
    "name": "Guild toll chit",
    "description": "Stamped chit proving toll paid at the Crossing Gate.",
    "prompt_blurb": "toll chit",
    "tags": ["document"],
    "slot": "pocket",
    "stackable": false,
    "default_qty": 1,
    "used_by": ["ashfall_crossing"]
  },
  "ash-filter-mask": {
    "id": "ash-filter-mask",
    "name": "Ash-filter mask",
    "description": "Cloth and resin mask; reduces ash-lung exposure on the Rim.",
    "prompt_blurb": "ash filter mask",
    "tags": ["worn"],
    "slot": "face",
    "stackable": false,
    "default_qty": 1,
    "used_by": ["ashfall_crossing"]
  }
}
```

---

## 9. Characters — fully filled library card

`library/characters/mira_ashford.json` — NPC mind + template:

```json
{
  "name": "Mira Ashford",
  "type": "character",
  "portrait": "",
  "age": 28,
  "gender": "woman",
  "height": "168 cm",
  "species": "human",
  "eye_color": "gray-green",
  "fav_food": "black tea, hard bread",

  "appearance": "Lean build, ash-stained coat, Guild-gray scarf at the throat. Ember-salt vial on belt; ash-filter mask hanging at chest. Short dark hair; hands scarred from rim work.",

  "personality": "Pragmatic, dry humor, allergic to bureaucracy.",
  "psychology_and_rp": "Caravan-born; trusts coin and contracts over oaths. Hates the Church's ash-lung denial. Will not waste Stamina on showy rites.",
  "speech_style": "Short sentences. Dry irony. Avoids titles unless mocking them.",
  "combat_behavior": "Opens with Ash Veil or reposition; saves Ember Lance for armored targets. Retreats if Stamina below 20.",

  "background": "Former Free Company scout; provisional Guild membership after a rim rescue.",
  "first_message": "You're blocking the gate line, {{user}}.",
  "scenario": "A rim escort contract goes wrong when bandits shadow the convoy route.",
  "starting_scenarios": [
    {
      "title": "Gate papers",
      "scenario": "Mira needs toll papers checked before the Guild office closes at sundown."
    }
  ],
  "mes_example": "\"Guild rate or market rate — pick one and stop hovering.\"",

  "dialogue_templates": [
    "\"We move at dawn or we don't move.\"",
    "\"That's not ash on your collar. That's stupidity.\""
  ],

  "goals": ["Escort the next convoy without losing ember-salt"],
  "enemies": ["Rim bandits", "Cinder Church agitators"],

  "base_techniques": ["ember-lance", "ash-veil", "caldera-sprint"],
  "inventory": [
    { "id": "ember-salt-vial", "name": "Ember-salt vial", "qty": 2, "tags": ["consumable"] },
    { "id": "ash-filter-mask", "name": "Ash-filter mask", "qty": 1, "tags": ["worn"] },
    { "id": "guild-toll-chit", "name": "Guild toll chit", "qty": 1, "tags": ["document"] }
  ],

  "world_fields": {
    "guild_standing": "provisional",
    "ash_exposure": 12,
    "caravan_role": "scout"
  },

  "state": {
    "stats": { "hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100 },
    "form": "base",
    "conditions": [],
    "unlocked_techniques": ["Caldera Sprint"],
    "relationships": {
      "Ren Carver": "Market contact (wary ally)",
      "Guild Officer Kesh": "Toll adversary"
    }
  },

  "relationship_triples": [
    { "predicate": "Market contact (wary ally)", "object": "Ren Carver" },
    { "predicate": "Toll adversary", "object": "Guild Officer Kesh" }
  ]
}
```

**World link** — `worlds/ashfall_crossing/characters/mira_ashford.json`:

```json
{
  "_link": "mira_ashford",
  "_patch": {
    "goals": ["Get the player's help on a rim escort before sundown"]
  }
}
```

Add `ren_carver`, `guild_officer_kesh` the same way (shorter cards are fine for minor NPCs). See `library/characters/` and `worlds/ashfall_crossing/characters/` on disk.

### Persona in this world

Library persona (`type: "persona"`) — mind only. Mechanics live in the world instance patch. **A world may hold any number of personas**, each with its own patch; a chat picks one at deploy.

`library/characters/jordan_reed.json`:

```json
{
  "name": "Jordan Reed",
  "type": "persona",
  "portrait": "",
  "age": 24,
  "gender": "nonbinary",
  "appearance": "Travel cloak, mud-caked boots, courier satchel.",
  "personality": "Curious, stubborn, bad at hiding fear.",
  "psychology_and_rp": "New to the crossing; learns by asking the wrong questions loudly.",
  "speech_style": "Asks short questions; laughs when nervous.",
  "background": "Arrived with a debt and no Guild papers.",
  "first_message": "So this is Ashfall Crossing, {{user}}.",
  "mes_example": "{{char}}: \"How much for a mask that actually works?\"\n{{user}}: \"Depends who you ask.\"\n{{char}}: \"I'm asking you.\"",
  "dialogue_templates": [
    "\"I didn't come this far to turn back at the gate.\""
  ]
}
```

`worlds/ashfall_crossing/characters/jordan_reed.json` — mechanics patch (provisioned on Deploy or via **Your persona in this world**):

```json
{
  "_link": "jordan_reed",
  "_patch": {
    "goals": ["Pay off a Guild toll debt before the gate closes"],
    "base_techniques": ["caldera-sprint"],
    "inventory": [{ "id": "guild-toll-chit", "qty": 1 }],
    "world_fields": {
      "guild_standing": "none",
      "ash_exposure": 3,
      "caravan_role": "traveler"
    },
    "state": {
      "stats": { "hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100 },
      "form": "base",
      "conditions": []
    }
  }
}
```

Studio: Home → world → **Set up character** (provision) → Character editor with **Editing context** locked to `ashfall_crossing` → edit mechanics → **Save** (split-save: mind → library, mechanics → patch).

---

## 10. Optional media

| Asset | Path | Perfect-world note |
|-------|------|------------------|
| Cover | `cover/cover.webp` | Studio upload; shows on Home shelf |
| Portrait | `library/portraits/mira_ashford.png` | Or `worlds/.../portraits/` |
| BGM | `tracks/ashfall-wind-loop.mp3` + `tracks/metadata.json` | Link id in `config.tracks` |

`tracks/metadata.json` example:

```json
{
  "ashfall-wind-loop.mp3": ["downtime", "tense", "ash"]
}
```

---

## 10a. Structured locations (`locations.json`)

When a world has **multiple rooms or areas** that players navigate between, define them in `locations.json`:

```json
[
  {
    "id": "crossing_gate",
    "name": "Crossing Gate",
    "description": "Twin stone pillars mark the toll point. Guild scribes sit at weathered tables, ledgers stacked higher than their heads. Caravans queue past dawn until dusk.",
    "parent": null
  },
  {
    "id": "ember_market",
    "name": "Ember Market",
    "description": "Open-air stalls arranged in concentric rings around a central brazier. Vendors shout salt prices. Ash fog rolls thick; faces disappear at 5m.",
    "parent": null
  },
  {
    "id": "ember_market_north_corner",
    "name": "North Corner (Ember Market)",
    "description": "Quieter stall cluster where specialty traders sell repair tools and smuggled goods. Fewer eyes here.",
    "parent": "ember_market"
  }
]
```

**Runtime effect:** Players run `/location "Ember Market"` to set scene context; characters' `location.current` attribute persists in memory. Narration can reference the current location implicitly.

**Not indexed for retrieval:** locations are spatial state, not NCE content. Put ambient location lore in `world.json` under a `locations` section (as shown in the exemplar at line 243).

---

## 10b. Starting scenarios (`scenarios.json`)

When players deploy the world, they can pick from multiple opening scenarios:

```json
[
  {
    "title": "Ash Arrives",
    "scenario": "Ash drifts over the crossing. The night bell hasn't rung yet, and someone is already arguing about tolls at the gate."
  },
  {
    "title": "Rim Ambush",
    "scenario": "Word hits the Crossing Gate before the bodies do: a Free Company train was hit on the Caldera Rim."
  }
]
```

**Studio workflow:** World editor → **Starting Scenarios** panel. Add, edit titles and opening guidance.

**Deploy wizard:** Step 2 shows scenario picker. Chosen text becomes `starting_scenario` for turn 0.

---

## 11. What you can leave empty

A world is still **shippable** without every optional file:

| Skip if… |
|----------|
| `world_lore.json` | Your `world.json` sections are short and scene keywords match section topics |
| `dialogue_exchanges.jsonl` | You rely on per-character `mes_example` / `dialogue_templates` |
| `universe.json` events | Fresh campaign, no cross-session continuity yet |
| `tracks` | No BGM |
| `character_schema` | `lore: false` or no per-PC identity fields needed |
| `rag` block | Defaults apply; set in Settings → Embeddings globally |
| World technique/item patches | Library text is enough |

---

## 13. Perfect-world verification checklist

After authoring, run this:

- [ ] **Save world** in Studio — `nce_index.json` timestamp updates
- [ ] **Lint** (World editor) — no broken technique/item/character links
- [ ] **Catalog verify** — `POST /api/studio/world/ashfall_crossing/catalog-verify` with a combat query
- [ ] **Deploy** — intro message, roster, persona if any
- [ ] **Turn 1** — Diagnostics: `<immediate_lore>` / NCE block contains expected keywords
- [ ] **Say a proper noun** — e.g. “ember market” — NCE debug shows `world_lore` or section hit
- [ ] **`/inv`** — matches character JSON
- [ ] **Mention a technique** — Lane M retrieves `ember-lance` description

---

## 14. Related docs

| Doc | Use |
|-----|-----|
| [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md) | Quick structural reference |
| [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) | Studio-first build order |
| [DATA_GUIDE.md](./DATA_GUIDE.md) | Every field explained |
| [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md) | Quality + token discipline |
