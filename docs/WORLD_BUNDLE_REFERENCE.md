# World bundle reference (ideal on-disk shape)

**Purpose:** Quick structural reference — folder layout and minimal JSON shapes.  
**Tutorial:** [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md). **Quality / wiki conversion:** [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md). **Play:** [USER_GUIDE.md](./USER_GUIDE.md).

---

## Do we have a “perfect” world on disk?

| Source | Status |
|--------|--------|
| `worlds/ashfall_crossing/` | Shipped demo. Copy this folder. |
| `worlds/standalone/` | Engine mode. `config.json` only. |
| `library/characters/*.json` | The four Ashfall cards. |
| `library/techniques.json` | Technique catalog shape. |

**This document** is the structural quick reference. Copy shapes from Ashfall on disk, not from retired guides.

---

## Folder layout

```
worlds/<world_slug>/
  config.json          # simulation law, math, linked library IDs
  world.json           # lore sections (NCE source)
  locations.json       # optional structured spatial nodes (rooms, areas)
  factions.json        # optional groups: members, goals, allies, enemies
  storylines.json      # optional trouble that builds up with story time
  scenarios.json       # optional starting scenario presets for deploy
  hard_rules.json      # optional world-scoped hard rules (synced to SQLite)
  nce_index.json       # COMPILED — do not hand-edit; regenerated on world save
  techniques.json      # optional per-world technique patches (by id)
  items.json           # optional per-world item patches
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

**Slug rules:** lowercase `a-z`, `0-9`, `_`, `-`; must match folder name. Use `setting` (not `setting_ashfall`) for always-on NCE premise.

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
    "post_narration_checks": { "enabled": true, "weapon_proximity_chars": 160 }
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
  "tracks": []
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
| Per-faction keys (`faction_guild`, …) | Valid; prefer one `factions` list unless entries are very long |

Put **names players will type** (places, factions, proper nouns) inside section **text**, not only in the JSON key.

For entity-specific triggers (`Vegan Hand`, `Sera`), use `worlds/<id>/world_lore.json` or `lorebooks/*.json` with explicit `keys` arrays (lorebook format).

---

## Library character (`library/characters/<id>.json`)

Canonical **mind + template** for NPCs. Personas use `"type": "persona"`.

```json
{
  "name": "Guild Officer Kesh",
  "type": "character",
  "appearance": "Gray Guild sash, ledger board, ash-filter mask pushed up on forehead.",
  "personality": "Procedural, unflappable. Believes toll law keeps the crossing alive.",
  "speech_style": "Flat commands. No small talk.",
  "combat_behavior": "Calls backup; does not duel alone.",
  "goals": ["Zero contraband through the Gate this week"],
  "enemies": ["Smugglers"],
  "base_techniques": ["ash-veil"],
  "inventory": [],
  "state": {
    "form": "base",
    "conditions": [],
    "relationships": {}
  }
}
```

**Gear lock:** if it's in combat, it must be in `appearance` and/or `inventory`.

---

## World cast stub (`worlds/<w>/characters/<id>.json`)

Linked NPC — engine merges library card + world file:

```json
{
  "_link": "guild_officer_kesh"
}
```

World-only override (delta), not a full re-author:

```json
{
  "_link": "guild_officer_kesh",
  "_patch": {
    "location": "Crossing Gate",
    "work_location": "Crossing Gate"
  }
}
```

### Persona instance in a world

```json
{
  "_link": "jordan_reed",
  "_patch": {
    "type": "persona",
    "persona_instance": true,
    "base_techniques": ["starter-tech"],
    "state": { "stats": { "hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100 } }
  }
}
```

Mind stays in `library/characters/jordan_reed.json`; mechanics live in `_patch` only. **A world may hold any number of personas**, one file each.

---

## Technique (library + optional world patch)

**Global** (`library/techniques.json`):

```json
{
  "ember-lance": {
    "id": "ember-lance",
    "name": "Ember Lance",
    "description": "Short-range ash-rite strike. Channels ember-salt along a blade. Piercing heat in a 2m line. Requires ember-salt.",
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
| `factions.json` | Groups with members, goals, allies and enemies; a faction name works as a secret's audience |
| `storylines.json` | Trouble that grows in stages while story time passes; who drives it, who is against them, where it shows, how it can end |
| `scenarios.json` | Opening presets; a picked scenario is the session starting message |
| `hard_rules.json` | World-scoped hard rules (`{ "hard_rules": [{ "id"?, "text" }] }`); synced to SQLite on save/load |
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
| [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md) | Quality rules; wiki→content conversion contract |
| [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) | Studio walkthrough, build order |
| [USER_GUIDE.md](./USER_GUIDE.md) | Play, deploy, slash commands |
| [AGENT_ARCHITECTURE.md](./architecture/AGENT_ARCHITECTURE.md) | Engine, NCE lanes, turn pipeline |
