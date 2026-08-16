# World bundle reference (ideal on-disk shape)

**Purpose:** Quick structural reference — folder layout and minimal JSON shapes.  
**Full exemplar** (every field filled, NCE-optimized sample data): [PERFECT_WORLD_GUIDE.md](./PERFECT_WORLD_GUIDE.md).  
**Tutorial:** [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md). **Field glossary:** [DATA_GUIDE.md](./DATA_GUIDE.md).

---

## Do we have a “perfect” world on disk?

| Source | Status |
|--------|--------|
| `worlds/ashfall_crossing/` | **Full reference pack** — every layer filled; see [PERFECT_WORLD_GUIDE.md](./PERFECT_WORLD_GUIDE.md). Re-seed: `python scripts/seed_ashfall_crossing.py` |
| `worlds/jjk/` | Referenced in older docs; **mostly removed** (only `nce_index.json` may remain). Do not copy prose from git history blindly. |
| `worlds/scott_pilgrims_precious_little_elephanttavern/` | **Thin scaffold** — good `config.json` / NCE shell, placeholder lore. |
| `worlds/standalone/` | Minimal config + many `_link` character stubs — good for **link pattern**, not lore. |
| `library/characters/*.json` | Real character cards (e.g. `maki.json`, `kim_pine.json`) — good for **NPC shape**. |
| `library/techniques.json` | Full technique catalog — good for **technique entry shape**. |

**This document** is the structural quick reference. For a **fully populated exemplar world** (all layers, NCE tuning), see [PERFECT_WORLD_GUIDE.md](./PERFECT_WORLD_GUIDE.md).

---

## Folder layout

```
worlds/<world_slug>/
  config.json          # simulation law, math, linked library IDs
  world.json           # lore sections (NCE source)
  locations.json       # optional structured spatial nodes (rooms, areas)
  scenarios.json       # optional starting scenario presets for deploy
  nce_index.json       # COMPILED — do not hand-edit; regenerated on world save
  techniques.json      # optional per-world technique patches (by id)
  items.json           # optional per-world item patches
  examples.json        # optional tiered narration few-shots
  universe.json        # optional cross-session metadata
  characters/          # cast stubs or overrides (one file per id)
    <char_id>.json
  cover/               # optional cover image (Studio upload)
  portraits/           # optional world-scoped portraits
  tracks/              # optional BGM files + metadata.json

library/
  characters/<id>.json # canonical NPC / persona minds
  techniques.json      # global technique definitions
  items.json           # global item definitions
  tracks.json          # global track catalog
```

**Slug rules:** lowercase `a-z`, `0-9`, `_`, `-`; must match folder name. Use `setting` (not `setting_toronto`) for always-on NCE premise.

---

## `config.json` — ideal shape

```json
{
  "world_name": "Ashfall Crossing",
  "system_directive": "You simulate a frontier trade town under volcanic ash. Track injuries, reputation, and scarce supplies. Death is permanent. Grounded, sensory prose. Short sentences under fire; longer when safe.",
  "narrator_style": "",
  "mechanics": true,
  "lore": true,
  "forbidden_words": ["the air shimmers", "a chill runs down"],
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
      { "name": "Ultimate", "triggers": ["ultimate", "final", "rite of unbinding"], "cost": 40, "cooldown": 3 },
      { "name": "Standard", "triggers": [""], "cost": 10, "cooldown": 0 }
    ],
    "trait_overrides": {}
  },
  "ui_config": {
    "resources": [
      { "key": "hp", "display": "HP", "color": "#ff4444", "max_key": "max_hp" },
      { "key": "energy", "display": "Stamina", "color": "#8844ff", "max_key": "max_energy" }
    ],
    "show_cooldowns": true,
    "show_status_effects": true,
    "show_turn_counter": true
  },
  "system_runtime": {
    "post_narration_checks": { "enabled": true, "weapon_proximity_chars": 160 },
    "token_economy": "moderate"
  },
  "nce": {
    "enabled": true,
    "scan_depth": 4,
    "max_token_budget": 2800,
    "decay_rate": 0.65,
    "min_salience": 0.1,
    "max_graph_depth": 1,
    "max_chunks_per_entry": 2,
    "match_whole_words": false
  },
  "character_schema": [
    { "name": "guild_standing", "type": "text", "values": [] },
    { "name": "ash_exposure", "type": "number", "values": [] }
  ],
  "techniques": ["ember-lance", "ash-veil"],
  "items": ["ember-salt-vial"],
  "tracks": ["mixkit-driving-ambition-32"]
}
```

| Block | Required? | Notes |
|-------|-----------|--------|
| `system_directive` | **Yes** | Narrator orders: simulation contract + prose voice. Injected every turn. |
| `narrator_style` | Legacy | Folded into `system_directive` at play time and on Studio save. |
| `mechanics` / `lore` | **Yes** | Gate techniques vs schema / lore injection |
| `system_math` | If `mechanics: true` | Stat names, tiers, trait overrides |
| `techniques` / `items` / `tracks` | When using those systems | **Library id allow-lists** — ids must exist in `library/` |
| `character_schema` | If `lore: true` | **Array of rows**, not a flat object (Studio schema editor) |
| `nce` | Recommended | Leave defaults until prompts feel bloated |
| `forbidden_words` | Optional | Style bans (not hard rules) |

---

## `world.json` — ideal shape

One **topic per key**. Values are **plain strings** (prose, bullets, numbered lists) — not nested JSON inside a section.

```json
{
  "intro_message": "Ash drifts over the crossing. The night bell hasn't rung yet.",

  "setting": "A fortified caravan hub on a dead volcano caldera. Winters are ash-gray; trade runs on ember-salt and reputation.",

  "factions": "1. Ash Guild — controls tolls and ash-rites licensing.\n2. Free Companies — mercenary caravans; pay in coin, not oaths.\n3. Cinder Church — miracle workers who deny ash-lung exists.",

  "locations": "1. The Crossing Gate — toll booths and Guild scribes.\n2. Ember Market — open-air stalls; ember-salt sold by the pinch.\n3. Caldera Rim — unstable trails; ambush common.",

  "physics": "1. Ash-rites draw heat from ember-salt.\n2. Overuse causes ash-lung (coughing, −Stamina regen).\n3. Death is permanent unless a save point is recorded (rare).",

  "economy": "Scarcity is real: food, salt, and medicine are tracked. Barter is common; Guild script is accepted at tolls only."
}
```

### NCE-oriented rules

| Key | Role |
|-----|------|
| `setting` | **Always-on** premise (only `setting` and `description` are NCE constants) |
| `intro_message` | Session opening line only — **not** indexed for lore retrieval |
| `factions`, `physics`, `locations`, … | Topical sections; activate when their **section id phrase** appears in recent chat, or via graph/salience from other hits |
| Per-faction keys (`faction_guild`, …) | Valid but **not** DATA_GUIDE default; prefer one `factions` list unless entries are very long |

Put **names players will type** (places, factions, proper nouns) inside section **text**, not only in the JSON key.

For entity-specific triggers (`Todd Ingram`, `Ramona`), use `worlds/<id>/world_lore.json` or `lorebooks/*.json` with explicit `keys` arrays (lorebook format).

---

## Library character (`library/characters/<id>.json`)

Canonical **mind + template** for NPCs. Personas use `"type": "persona"`.

```json
{
  "name": "Maki Zenin",
  "type": "character",
  "portrait": "",
  "appearance": "Athletic build, dark green hair tied up. CE-infused glasses. Polearm or cursed tool visible.",
  "personality": "Fierce, blunt, pragmatic.",
  "psychology_and_rp": "Fierce, blunt, pragmatic. Spite-driven toward the Zenin clan.",
  "speech_style": "Aggressive, blunt. Drops honorifics.",
  "combat_behavior": "Closes distance fast; weapon specialist; reads terrain.",
  "base_techniques": ["heavenly-restriction-incomplete"],
  "inventory": [
    { "id": "ce_glasses", "name": "CE-infused glasses", "qty": 1, "tags": ["worn"] }
  ],
  "goals": ["Become head of the Zenin Clan"],
  "enemies": ["Zenin Clan"],
  "state": {
    "stats": { "hp": 100, "max_hp": 100, "energy": 50, "max_energy": 50 },
    "conditions": [],
    "relationships": { "Yuta Okkotsu": "Classmate (Ally)" }
  }
}
```

**Gear lock:** if it's in combat, it must be in `appearance` and/or `inventory`.

---

## World cast stub (`worlds/<w>/characters/<id>.json`)

Linked NPC — engine merges library card + world file:

```json
{
  "_link": "maki"
}
```

World-only override (delta), not a full re-author:

```json
{
  "_link": "maki",
  "_patch": {
    "goals": ["Escort the caravan through the caldera"],
    "state": { "stats": { "hp": 80, "max_hp": 100 } }
  }
}
```

### Persona instance in a world

```json
{
  "_link": "jack_doyle",
  "_patch": {
    "type": "persona",
    "persona_instance": true,
    "base_techniques": ["starter-tech"],
    "state": { "stats": { "hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100 } }
  }
}
```

Mind stays in `library/characters/jack_doyle.json`; mechanics live in `_patch` only. **A world may hold any number of personas**, one file each.

---

## Technique (library + optional world patch)

**Global** (`library/techniques.json`):

```json
{
  "ember-lance": {
    "id": "ember-lance",
    "name": "Ember Lance",
    "description": "ROOT. Short-range ash-rite strike. MECHANISM: Channels ember-salt along a blade. OUTPUT: Piercing heat in a 2m line. LIMITATION: 15 Stamina; requires ember-salt.",
    "cost": "15 Stamina",
    "requirements": "Ember-salt on person",
    "tags": ["offensive", "ash-rite"],
    "used_by": ["ashfall_crossing"]
  }
}
```

**World patch** (`worlds/<w>/techniques.json`) — only overrides:

```json
{
  "ember-lance": {
    "description": "In Ashfall, Ember Lance requires Guild-licensed ember-salt."
  }
}
```

Ids in `config.techniques`, `character.base_techniques`, and library must **match exactly** (kebab-case).

---

## Optional files

| File | When to use |
|------|-------------|
| `locations.json` | Structured spatial nodes (rooms, areas with parent map) for multi-room scenes |
| `scenarios.json` | Opening scenario presets for deploy wizard picker |
| `examples.json` | Tiered few-shot narration (`downtime`, `tier1`, …) |
| `dialogue_exchanges.jsonl` | Multi-character style reference lines |
| `world_lore.json` | Lorebook entries with explicit `keys` for NCE |
| `lorebooks/*.json` | Per-character or topic lorebooks |
| `cover/cover.webp` | Home / Studio shelf art |
| `tracks/` + `metadata.json` | World BGM |

---

## Checklist (ship-ready world)

- [ ] `config.json`: directive, style, math, `mechanics`/`lore`, linked technique/item/track ids
- [ ] `world.json`: `setting` + topical sections; optional `intro_message`
- [ ] World saved once so `nce_index.json` is fresh
- [ ] Library characters with appearance, speech, combat; techniques granted match config ids
- [ ] Cast linked under `worlds/<w>/characters/` (`_link` stubs)
- [ ] Playtest: normal turn, `/inv`, lore keyword, Diagnostics prompt blocks

---

## Related docs

| Doc | Use for |
|-----|---------|
| [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) | Studio walkthrough, build order |
| [DATA_GUIDE.md](./DATA_GUIDE.md) | Full field reference, personas, anti-patterns |
| [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md) | Quality and token discipline |
| [SYSTEM_ARCHITECTURE.md](./SYSTEM_ARCHITECTURE.md) | NCE lanes, turn pipeline |
