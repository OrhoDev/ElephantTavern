# ElephantTavern — Authoring Guide

**Purpose:** How to write *good* worlds, characters, techniques, items, statuses, and related content so Play stays coherent, searchable, and mechanically honest.

**Audiences**

| Reader | Use this doc for |
|--------|------------------|
| Human authors | Quality rules, field meanings, what to put where |
| Wiki → content AIs | Conversion contract: what to emit, what to omit, how to split a wiki |
| Studio users | Same rules as disk; Studio is an editor over `library/` + `worlds/` |

**Related docs**

| Doc | Role |
|-----|------|
| [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) | Studio / disk build order and walkthrough |
| [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md) | Exact folder layout and JSON shapes |
| [USER_GUIDE.md](./USER_GUIDE.md) | Playing, Deploy, slash commands |
| In-app Studio **?** | Short UI-oriented summary of this material |

**Reference pack on disk:** `worlds/ashfall_crossing/` + `library/`.

---

## Table of contents

1. [Mental model](#1-mental-model)
2. [Wiki → ElephantTavern conversion contract](#2-wiki--elephanttavern-conversion-contract)
3. [IDs, links, and the three-place rule](#3-ids-links-and-the-three-place-rule)
4. [Suggested build / emit order](#4-suggested-build--emit-order)
5. [Worlds](#5-worlds)
6. [Lore (`world.json`)](#6-lore-worldjson)
7. [Characters](#7-characters)
8. [Personas](#8-personas)
9. [Techniques](#9-techniques)
10. [Items](#10-items)
11. [Statuses](#11-statuses)
12. [Tracks](#12-tracks)
13. [Hard rules](#13-hard-rules)
14. [Locations, scenarios, style samples](#14-locations-scenarios-style-samples)
15. [Character schema and world fields](#15-character-schema-and-world-fields)
16. [Quality checklists](#16-quality-checklists)
17. [Common mistakes](#17-common-mistakes)

---

## 1. Mental model

ElephantTavern is a **simulation engine**, not a chat frontend.

> LLMs narrate. Python + JSON catalogs + SQLite hold truth.

| Layer | Role |
|-------|------|
| **Library** (`library/`) | Reusable definitions: characters, techniques, items, statuses, tracks |
| **World** (`worlds/<slug>/`) | One setting: narrator law, lore, allow-lists, cast links, optional patches |
| **Live session** | Immediate HP, inventory, scene — not authored wiki text |
| **Narration / retrieval** | Untrusted color; never the source of mechanical truth |

**Rule of thumb:** define content in the **library**, then **link IDs** on the world and on each character. Do not paste the same ability prose into five character bios and nowhere in `techniques.json`.

### Characters vs personas

| Type | `"type"` | Linked into world cast? | Role |
|------|----------|-------------------------|------|
| Character | `"character"` (default) | Yes | NPC or playable world cast member |
| Persona | `"persona"` | No | Player identity shell picked at Deploy as “you” |

### Global template vs world patch

When editing a character:

- **Global Template** → `library/characters/<id>.json` (shared card).
- **World context** → gear, vitals, presence, and world-only fields go to `worlds/<slug>/characters/<id>.json`. Personality, appearance, voice, and openings still write the shared library card.

Converters should emit a clean **library** card first, then a thin world stub `{ "_link": true }` (or `{ "_link": "<id>" }` / `_patch` as needed). Prefer patches over duplicating full cards per world.

### Lore-only vs mechanics-on

| Mode | `config.mechanics` | Still write |
|------|--------------------|-------------|
| Lore / drama | `false` | Lore, voice, appearance, hard rules if needed |
| Full sim | `true` | Techniques, items, combat behavior, costs, statuses as needed |

Skip inventing combat kits for pure slice-of-life wiki dumps unless the source has powers.

---

## 2. Wiki → ElephantTavern conversion contract

Use this section as the system brief for an AI that turns wiki pages (or similar dumps) into ElephantTavern JSON.

### Goals

1. Produce **playable, linked** content — not a mirrored wiki dump.
2. Prefer **dense, keyword-rich** prose the engine can retrieve.
3. Separate **setting truth** (lore), **voice** (characters), **catalog mechanics** (techniques/items/statuses), and **enforceable constraints** (hard rules).
4. Keep **stable kebab-case ids**; never rename casually after linking.

### What to extract from a wiki

| Wiki material | Target |
|---------------|--------|
| Setting / geography / timeline | `world.json` lore sections |
| Factions, orgs, religions | `factions` (and related) lore sections |
| Magic / physics / power system | `physics` (or equivalent) + `system_directive` + `terminology` |
| Named abilities / spells / jutsu | `library/techniques.json` (+ grants on characters) |
| Gear, reagents, artifacts | `library/items.json` (+ inventory / appearance) |
| Conditions, buffs, diseases | `library/status.json` |
| Character pages | `library/characters/<id>.json` |
| Player OC / SI shell | persona card (`"type": "persona"`) |
| “Cannot / always / never” world laws | Hard rules (not lore paragraphs) |
| Rooms / sites for `/location` | `locations.json` |
| Opening hooks | `scenarios.json` and/or `intro_message` / character `first_message` |

### What **not** to dump wholesale

- Full wiki markup, categories, citation spam, “See also”, navboxes.
- Multi-page character essays as one `background` blob — compress to playable fields.
- Ability text only inside a character bio with no technique catalog entry.
- Vague tone notes as hard rules (“feel cinematic”).
- Nested JSON inside lore section values (each section value is **one string**).
- Hand-edited `nce_index.json` (compiled on world save).

### Conversion pipeline (recommended emit order)

1. **World shell** — slug, `world_name`, `system_directive`, layers, terminology, `system_math` if mechanics on.
2. **Lore sections** — split topics; put player-typed names in the **text**.
3. **Statuses** (if any) → **techniques** → **items**.
4. **Characters** with grants + inventory + voice.
5. **World allow-lists** (`config.techniques` / `items` / `tracks`) and **cast links**.
6. Optional: locations, scenarios, hard rules, examples, tracks.
7. Emit a **link report**: every technique/item id → which characters + whether world-listed.

### Output hygiene for converters

- UTF-8 JSON, no trailing commas.
- Ids: `a-z`, `0-9`, `-` (kebab-case). Character **file stem = id**.
- Prefer **fewer, denser** lore sections over dozens of tiny stubs.
- Cap technique descriptions to dense prose: what it is, how it works, the effect, and limits (see §9). Do not stamp ROOT/MECHANISM labels into the text.
- Cap `mes_example` to a short exchange (3–8 lines), not a chapter.
- Prefer **concrete numbers** in costs/limitations when the wiki has them; invent consistent numbers only when mechanics are on and the source is silent — then keep them consistent across the kit.
- Mark uncertain inventions clearly in an optional `_converter_notes` sidecar if your pipeline supports it; do not put meta notes in fields the narrator will read.

### Placeholder tokens

Supported in some authored strings (e.g. openers / examples):

- `{{user}}` — player
- `{{char}}` — this character

Use them in `first_message` and `mes_example`. Do not leave unresolved wiki templates (`{{Infobox}}`, etc.) in any field.

---

## 3. IDs, links, and the three-place rule

For every technique or item used in play, **three places must agree**:

```
library/techniques.json          → defines "ember-lance"
worlds/<w>/config.json           → "techniques": ["ember-lance"]
library/characters/<id>.json     → "base_techniques": ["ember-lance"]
```

Same pattern for items (`config.items` + character `inventory[].id`).

| Symptom | Likely miss |
|---------|-------------|
| Move never retrieves / cannot fire | Missing world allow-list or character grant |
| `/give` cannot find item | Missing library def or world `items` list |
| Deploy / `/spawn` fails | Character not linked under `worlds/<w>/characters/` |
| Soft / broken avatar | Tiny or missing portrait; prefer ≥256×256 square |

Studio can auto-add missing grant ids to the world allow-list on character save; converters writing files must still fill `config.techniques` / `config.items` themselves.

---

## 4. Suggested build / emit order

1. Create world (slug + display name) → save.
2. Lore + narrator orders.
3. Techniques / items / statuses in library → link to world.
4. Characters in library → grants + inventory → link cast.
5. Optional: tracks, hard rules, locations, scenarios, examples.
6. Lint / validate links → Deploy playtest.

---

## 5. Worlds

### Required sense of a world

A world answers, every turn:

1. **What is this place?** (`system_directive` + `setting` lore)
2. **What words and systems do we use?** (`terminology`, forbidden words, combat labels)
3. **What catalogs are legal here?** (technique / item / track allow-lists)
4. **Who can show up?** (cast links)

### `config.json` — fields that matter for quality

| Field | Write it like… |
|-------|----------------|
| `world_name` | Clear display title |
| `system_directive` | Simulation contract + prose voice in one block: what to track, what is permanent, tone under pressure vs calm. This is injected often — keep it sharp, not a novel. |
| `narrator_style` | Legacy; fold into `system_directive` and leave empty |
| `mechanics` / `lore` | Gates combat kits vs lore/schema injection |
| `forbidden_words` | Specific cliché phrases to ban (“the air shimmers”), not themes |
| `terminology` | In-world labels: magic system name, energy name, ultimate name |
| `system_math` | Stat display names, base caps, ability tiers (when mechanics on) |
| `nce` | Leave defaults until prompts are bloated or lore is missing |
| `character_schema` | **Array of field rows**, not a flat object |
| `techniques` / `items` / `tracks` | Id allow-lists only |

### Writing a strong `system_directive`

Good directives are **testable and local**:

- Setting one-liner.
- What the narrator must track (injuries, reputation, scarce supplies, hierarchy…).
- Stakes (death permanence, soft fails, comedy physics…).
- Prose rules (sensory, short under fire, no purple clichés…).

**Weak:** “Be immersive and fun.”  
**Strong:** “Frontier trade town under volcanic ash. Track injuries, Guild reputation, and ember-salt scarcity. Death is permanent. Grounded sensory prose; no floating magic sparkles.”

### Cover image

Used on Home and as Narrator avatar in omniscient world play. Prefer a clear **square** image.

---

## 6. Lore (`world.json`)

Lore is `section_key → string`. One topic per key. Values are **plain prose** (bullets and numbered rules OK). Newlines (`\n`) are fine. **No** nested objects inside a section.

### Recommended keys

| Key | Role |
|-----|------|
| `setting` | Always-on premise (NCE constant with `description`) — write this first |
| `intro_message` | Session opening line only — **not** lore-retrieved |
| `factions` | Named groups players will mention |
| `locations` | Place names + one-line hooks (distinct from structured `locations.json`) |
| `physics` | Power system / natural law |
| `economy`, `culture`, … | Extra topical blocks as needed |

Custom snake_case keys are fine when the setting needs them. Prefer consolidating tiny stubs into denser sections.

### Writing for retrieval (NCE)

- Put **names players will type** in the **text**, not only in the JSON key.
- Prefer lists of concrete facts over essay voice.
- After large lore edits, **save the world** so `nce_index.json` recompiles. Do not hand-edit the index.
- Entity-specific triggers (proper nouns that should always pull a blurb) belong in lorebook / `world_lore.json` with explicit `keys` when section text alone is not enough.

### Wiki conversion tips for lore

| Wiki pattern | Do this |
|--------------|---------|
| Long “History” page | Compress into `setting` + 1–2 timeline bullets; move character-specific history onto character cards |
| Power-system essay | `physics` numbered rules + mirror labels in `terminology` / techniques |
| Location list | Lore `locations` for retrieval; `locations.json` only if you want `/location` rooms |
| Faction page per org | One `factions` section with numbered entries unless each faction is huge |

---

## 7. Characters

Characters are the highest-leverage authored objects for dialogue quality.

### Field map (quality-focused)

| Field | Priority | Guidance |
|-------|----------|----------|
| `name` | Required | Display name; stable id = filename stem |
| `appearance` | High | Body, face, and **worn clothes** only. Do not write kinetic prop poses (`holds…`, `carrying…`, `always nearby`). Carried or fight gear goes in `inventory`; narrator must not invent gear outside appearance + inventory. |
| `speech_style` | **Critical** | Rhythm, diction, taboos, formality. One dense paragraph beats adjectives alone. |
| `mes_example` / `example_dialogue` | **Critical** | Short `{{char}}` / `{{user}}` exchange showing voice. Strongest lever for dialogue quality. |
| `personality` | High | How they think, what they protect, and how they break |
| `background` | Medium | Compressed history; not a wiki article |
| `combat_behavior` | High if mechanics | How they fight, disengage, prioritize targets |
| `first_message` | Medium | Opening line for chats / intros; use `{{user}}` when useful |
| `scenario` / `starting_scenarios` | Optional | Opening presets (`first_message` + `context`; legacy `scenario` fills both) |
| `base_techniques` | If mechanics | Library technique ids (innate kit) |
| `inventory` | If items | `[{ "id": "...", "qty": n }]` — carried gear and artifacts; worn clothes stay in appearance |
| `agendas` | High for NPCs | Structured goals (see below); `goals` may be derived for compatibility |
| `enemies` | Medium | Named threats / factions |
| `secrets` | Medium | Private facts for intent — not open narration |
| `relationship_triples` / `state.relationships` | Medium | Stance toward other **names** |
| `world_fields` | When schema exists | Values for world-defined schema rows |
| `portrait` | Optional | Prefer Studio upload; avoid dead CDN URLs |

### Agendas (goals)

Prefer structured agendas over bare strings:

```json
"agendas": [
  {
    "goal": "Collect overdue Guild tolls before night bell",
    "priority": 4,
    "blocking_condition": "Cannot leave the gate while the night bell is overdue"
  }
]
```

| Field | Notes |
|-------|-------|
| `goal` | Concrete, pursuable in play |
| `priority` | 1–5 (higher = more urgent) |
| `blocking_condition` | Optional; when this is true, the goal is blocked |

Legacy `"goals": ["..."]` still works; converters should emit `agendas` when priority/blocking matter.

### Secrets

```json
"secrets": [
  {
    "id": "ember-debt",
    "body": "Owes the Ash Guild three unpaid rite licenses.",
    "audiences": ["intent"],
    "reveal": { "flags": ["guild_audit"] }
  }
]
```

- `body` is private simulation fuel for NPC intent and the rules check — not flavor the narrator should blurt.
- Keep ids stable; keep bodies short and factual.
- In play, a person can tell a secret they hold when the story has earned it or forced it. Asking is not enough. What they want, what they fear and how they feel about the player all count, so write goals and relationships that pull both ways. `reveal` rules still open a secret without anybody deciding.

### Relationships

Prefer triples when you have context:

```json
"relationship_triples": [
  { "object": "Mika Tanaka", "predicate": "Ally (cautious)", "context": "Shared a rim run last winter" }
]
```

`state.relationships` map form (`"Mika Tanaka": "Ally (cautious)"`) is also accepted. Use **display names** that match cast names players will see.

A named relationship is `predicate`, `object`, and optional `context`. A `trusts` triple whose `object` is `{{user}}` and whose `strength` is between 0 and 1 is a starting attitude toward the player. Session start binds `{{user}}` to the deployed persona and writes that strength once. Later play owns the live relation. The card file keeps the token.

### Voice writing tips

- `speech_style` + `mes_example` outweigh long personality essays.
- Examples should sound like **them**, including rudeness, brevity, or formality.
- Avoid writing the narrator’s voice into the character card.
- Do not paste ability manuals into `background`; link techniques instead.

### Minimal strong NPC

Enough for a good scene:

1. `name`, `appearance`, `speech_style`, `mes_example`
2. `personality`
3. `combat_behavior` if mechanics on
4. At least one agenda
5. Linked techniques / inventory if they should use them
6. World cast stub

---

## 8. Personas

Player shells for Deploy → “you”.

```json
{
  "name": "Alex Mercer",
  "type": "persona",
  "personality": "Curious; reckless when cornered.",
  "speech_style": "Informal, quick.",
  "first_message": "\"So this is the crossing.\"",
  "mes_example": "{{user}}: \"Who runs this place?\""
}
```

- **Do not** put personas in the world cast list.
- World-specific HP / techniques for a persona belong in a **world persona instance patch**, not in every world’s copy of the mind.
- Keep personas lighter than NPCs; they are identity + voice, not full setting encyclopedias.

---

## 9. Techniques

Techniques are **named catalog abilities**. Players type names or keywords; retrieval (BM25) and Python gates decide what is legal.

### Required shape

```json
{
  "ember-lance": {
    "id": "ember-lance",
    "name": "Ember Lance",
    "description": "Short-range ash-rite strike. Channels ember-salt along a blade or rod. Piercing heat in a 2m line; ignites cloth. Fails without ember-salt on person; unlicensed use is a Guild crime.",
    "cost": "15 Stamina",
    "requirements": "Ember-salt on person; Guild license in Ashfall",
    "tags": ["offensive", "ash-rite"],
    "mechanics": {
      "energy_cost": 15,
      "cooldown": 0,
      "applies_status": "",
      "requires_technique": ""
    },
    "used_by": ["ashfall_crossing"]
  }
}
```

### Description (quality bar)

Write **plain prose**. Cover four things — without house-dialect labels:

| Cover | Meaning |
|-------|---------|
| What it is | One short phrase for the move |
| How it works | In-world mechanism |
| Effect | Concrete range, duration, or outcome |
| Limits | Failure modes, reagents, legal/social gates (numbers also live on `cost` / `mechanics`) |

Studio Architect may still emit optional `root_concept` / `mechanism` / `output` / `limitation` fields when converting a wiki; the engine **compiles those into a normal description** and strips any leftover `ROOT.` / `MECHANISM:` markup. Retrieval indexes **id, display name, tags, cost, requirements, and mechanics keywords**, not labels.

### Tags

Use short retrieval-friendly tags: `offensive`, `defensive`, `movement`, `ultimate`, plus setting tags (`ash-rite`, `guild`, …).

### `cost` / `requirements` vs `mechanics`

| Field | Role |
|-------|------|
| `cost`, `requirements` | Human + prompt text |
| `mechanics.energy_cost` | Integer energy drain enforced in Python |
| `mechanics.cooldown` | Turns of lockout after the turn it is used |
| `mechanics.impact_severity` | Damage when used on somebody: `none`, `minor`, `medium`, `major`, `fatal`. Each hit rolls a random number in the level's range: minor 3 to 8, medium 12 to 20, major 25 to 40, and `fatal` takes all HP. A world can set its own ranges in `system_math.damage_tiers`, for example `{"medium": [10, 18]}`, or in Studio. Use `none` for a shroud or a sprint. Left out, the technique only does damage through `/use` (as `medium`) |
| `mechanics.applies_status` | Status id/name applied on successful use |
| `mechanics.prerequisite` | Another technique that must be unlocked first |

Keep text cost and `energy_cost` **aligned**. If mechanics are off, text still helps the narrator; Python gates matter when mechanics are on.

### World patches

`worlds/<slug>/techniques.json` may override description/cost for that setting only. Do not fork an entire duplicate library entry per world unless the ability is truly different.

### Wiki conversion tips for techniques

- One wiki ability → one catalog entry (not one per character who has it).
- Put **canonical move names** and common aliases’ keywords in description/tags so typed player text hits retrieval.
- Punch/kick-style mundane actions are **not** techniques unless you intentionally catalog them.
- Ultimates: higher cost, cooldown, clear limits in the description, `ultimate` tag.

### Grants

- Innate: `base_techniques`
- Unlocked later: `state.unlocked_techniques`
- Always also list ids on the world allow-list

---

## 10. Items

```json
{
  "ember-salt-vial": {
    "id": "ember-salt-vial",
    "name": "Ember-salt vial",
    "description": "Glass vial of ember-salt; fuel for ash-rites.",
    "prompt_blurb": "Glass vial of glowing red salt.",
    "slot": "consumable",
    "stackable": true,
    "default_qty": 1,
    "tags": ["reagent"],
    "effects": "Powers one ash-rite technique",
    "used_by": ["ashfall_crossing"]
  }
}
```

| Field | Guidance |
|-------|----------|
| `description` | What it is / lore |
| `prompt_blurb` | Short visual cue for the model (≤ ~15 words) |
| `slot` | Organization: consumable, weapon, worn slot, etc. |
| `stackable` / `default_qty` | Stack behavior when granted |
| `effects` | Mechanical or usage note in plain language |
| `tags` | Filtering / retrieval |

**Gear lock:** worn clothes and body in **appearance**; carried or fight props in **inventory** only (no `holds…` / `carrying…` poses in appearance). The narrator must not invent gear outside those two fields.

Link ids in `config.items`. Character inventory uses library ids.

---

## 11. Statuses

Library file: `library/status.json`.

```json
{
  "stunned": {
    "id": "stunned",
    "name": "Stunned",
    "description": "Cannot use techniques while dazed.",
    "tags": ["control"],
    "mechanics": {
      "block_techniques": true,
      "tick": null,
      "adjust": null,
      "duration_default": 1,
      "auto_expire": true
    }
  }
}
```

| Mechanic | Meaning |
|----------|---------|
| `block_techniques` | Actor cannot use catalog techniques while active |
| `tick` | `{ "mode": "lose"|"gain", "amount": n, "stat": "hp"|"energy"|<bar key> }` per turn |
| `duration_default` / `auto_expire` | Default lifetime in turns |
| `adjust` | Optional stat adjust payload when used |

Techniques can reference a status via `mechanics.applies_status`. Play can also apply via narration extraction or `/condition`-style commands.

Write statuses as **named conditions the HUD and engine understand**, not as freeform wiki “status effects” essays.

A tick or adjust `stat` may name an attached bar key (`corruption`, `ammo`). Unknown keys do nothing useful until that bar is on the world.

---

## 11b. Bars

Library file: `library/bars.json`. HP and energy stay the two built-in stats. A bar is an extra pool (ammo, corruption, heat) with a number Python owns.

New character and new world open a short sheet first. The character sheet asks for a name, a greeting, a tagline, a description, and named relationships. Name is required. Tagline and description are stored as `personality`. Greeting is `first_message`. Save writes the same character file or `POST /authoring/create-world`. **More** opens the full editor. **Talk** and **Deploy** use the records that sheet just saved.

```json
{
  "corruption": {
    "id": "corruption",
    "name": "Corruption",
    "description": "How far the rite has taken them.",
    "tags": ["risk"],
    "color": "#6b2d5b",
    "minimum": 0,
    "maximum": 100,
    "start": 0,
    "bands": [
      {
        "min": 0,
        "max": 30,
        "caption": "Steady",
        "instruction": "They still choose their words.",
        "block_techniques": false,
        "tick": null
      },
      {
        "min": 70,
        "max": 100,
        "caption": "Lost",
        "instruction": "Speech slurs. They cannot shape a technique.",
        "block_techniques": true,
        "tick": { "mode": "lose", "amount": 1 }
      }
    ]
  }
}
```

Attach up to four bar ids on the world (`config.resource_bars`). Attach writes the HUD row (`ui_config.resources`: key, display, color, max key, bar id). Live sessions pick up newly attached bars on the next HUD sync (Chat focus, turn, or live poll) without a fresh Deploy. Values start at the bar's start and stay clamped to its range.

Each band is a range, a caption, and an optional effect already used by statuses: block techniques, or tick this bar. Python picks the band from the committed value. The caption is what the card shows under the bar. The instruction is one line in `<now>`. The narrator does not choose the caption.

What moves the number: a status tick or adjust on that key, the band's own tick, an analyst delta `resources.<id>` (clamped to the bar's range; an unknown id is dropped), or a god-mode edit on the card. `vitals.*` stays rejected.

---

## 12. Tracks

Background music in `library/tracks` (+ catalog metadata). Give a clear name and mood tags (`combat`, `social`, `downtime`). Link ids on `config.tracks`. Audio playback is device-local in Play; authoring is just catalog + allow-list.

---

## 13. Hard rules

Hard rules are **always-on constraints** checked before narration. They are not lore and not style tips.

| Good | Bad |
|------|-----|
| “Characters cannot fly unless a technique grants flight.” | “The world feels realistic.” |
| “NPCs cannot read minds unless a technique is active.” | “Magic is dangerous.” |
| “Death is permanent; no resurrection without a named rite.” | “Be dramatic.” |

**World pack (authoritative for world scope):** `worlds/<id>/hard_rules.json`

```json
{
  "hard_rules": [
    { "id": "no-flight", "text": "Characters cannot fly unless a technique grants flight." },
    { "text": "Death is permanent; no resurrection without a named rite." }
  ]
}
```

Studio → World → **Hard rules** (form or JSON toggle) writes that file and syncs into SQLite `rules` so compile/trigger gating still runs. Import may also send `hard_rules` on a config blob; those are migrated into `hard_rules.json` and are not kept in `config.json`.

- World rules: setting-wide (`hard_rules.json` → SQLite world scope).
- Character rules: scoped to that person (character card / Studio Rules API).
- `forbidden_words` in config are **style bans**; hard rules are **logic checks**.
- If no rules exist, that check has nothing to fire.
- Do **not** put enforceable constraints inside `world.json` lore sections.

Wiki “laws of the universe” and power-system hard limits → hard rules. Flavor history → lore.

---

## 14. Locations, scenarios, style samples

### Structured locations (`locations.json`)

Discrete rooms/sites for `/location`. Not NCE-indexed.

```json
[
  {
    "id": "crossing-gate",
    "name": "Crossing Gate",
    "description": "Toll booths and Guild scribes under ashfall.",
    "parent": null
  }
]
```

Use when spatial tracking matters (mansions, dungeons, multi-room hubs). Lore place lists alone do **not** create `/location` nodes.

### Starting scenarios (`scenarios.json`)

Deploy picker presets. `first_message` is the player-visible opening (replacing
`intro_message` when set). `context` is narrator oil until the first history
epoch compact. Legacy `scenario` fills both. World presets may also set
`location` and `characters`.

```json
[
  {
    "title": "Night Bell Overdue",
    "first_message": "Ash hangs low. The night bell has not rung. Toll lines are restless.",
    "context": "Keep the overdue bell as unresolved pressure; do not invent a cause yet."
  }
]
```

Voice for a scene comes from the world `system_directive` and each card's `speech_style` plus `mes_example`. There is no world few-shot file and no ensemble exchange file.

---

## 15. Character schema and world fields

When a world needs per-character mechanical fields (level, affiliation, gauge):

1. Define **schema rows** on the world (`character_schema` array).
2. Fill **values** on each character under `world_fields` (or Studio “World fields”).

```json
"character_schema": [
  { "name": "guild_standing", "type": "text", "values": [] },
  { "name": "ash_exposure", "type": "number", "values": [] }
]
```

Wrong: flat `{ "level": "number" }` object. Right: array of `{ name, type, values }`.

Types commonly: `text`, `number`, `enum`, `list`.

Converters: infer schema from recurring infobox fields; do not invent a unique field per character.

---

## 16. Quality checklists

### World ship checklist

- [ ] `system_directive` is concrete (trackables + stakes + prose rules)
- [ ] `setting` lore exists and names key places/factions in text
- [ ] Terminology matches technique/item language
- [ ] Technique / item / track ids on allow-lists exist in library
- [ ] Cast linked; Deploy roster makes sense
- [ ] Hard rules are testable (or omitted)
- [ ] World saved once (fresh `nce_index.json`)
- [ ] Playtest: normal turn, lore keyword, technique name, `/inv` if items exist

### Character quality checklist

- [ ] Appearance lists worn/carried gear that inventory claims
- [ ] `speech_style` + `mes_example` present and distinctive
- [ ] Agendas are pursuable, not wiki slogans
- [ ] Technique ids granted ⊆ world allow-list ⊆ library
- [ ] Secrets are private facts, not public bio
- [ ] Relationships use real cast display names

### Technique quality checklist

- [ ] Stable kebab-case `id` equals catalog key
- [ ] Description is plain prose covering what / how / effect / limits (no ROOT labels)
- [ ] Player-typed name keywords appear in name/description/tags
- [ ] Text `cost` aligns with `mechanics.energy_cost` when set
- [ ] Granted on the right characters and world-listed

### Converter self-check (AI)

- [ ] No wiki markup / templates left in fields
- [ ] Link report: every grant has library + world allow-list entries
- [ ] Personas not inserted into cast
- [ ] Lore section values are strings, not objects
- [ ] Invented mechanics (if any) are internally consistent
- [ ] `intro_message` not stuffed with encyclopedia text

---

## 17. Common mistakes

| Mistake | Fix |
|---------|-----|
| Ability only in character bio | Create technique + grant + world allow-list |
| Carried item only in appearance (kinetic pose) | Move to `inventory`; keep appearance to clothes/body |
| Renamed character file / id | Keep filename stem = id; update all links |
| Vague hard rules | Rewrite as enforceable sentences |
| Lore never appears | Keywords in section text; save world; use `setting` for premise |
| World missing on Home | Valid `config.json`; folder name = slug |
| Soft chat portraits | Larger square source (≥256×256) |
| Copying full wiki into `background` | Compress; move laws to rules; powers to techniques |
| Flat `character_schema` object | Use array of rows |
| Editing `nce_index.json` | Never — re-save world |

---

## Appendix A — Minimal linked set

Smallest coherent mechanics-on pack:

1. `worlds/demo/config.json` — directive, mechanics/lore on, `techniques: ["basic-strike"]`
2. `worlds/demo/world.json` — `setting` + optional `intro_message`
3. `library/techniques.json` — `basic-strike` with a plain what/how/effect/limits description
4. `library/characters/innkeeper.json` — voice fields + `base_techniques: ["basic-strike"]`
5. `worlds/demo/characters/innkeeper.json` — `{ "_link": true }`

Then Deploy and playtest.

## Appendix B — How authored data hits a turn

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

- **Lore** → NCE when keywords match.
- **Techniques** → retrieval + Python gates when names/keywords appear.
- **Characters** → profile / voice / inventory / relationships in prompts.
- **Hard rules** → checked before narration when defined.
- **Config** → math, tone, allow-lists, UI labels.

---

*Studio walkthrough: [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md). On-disk shapes: [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md). Playing: [USER_GUIDE.md](./USER_GUIDE.md).*
