# ElephantTavern - World & Character Authoring Guide

Practical guide for shipping high-quality worlds and characters. Extends `DATA_GUIDE.md` with discipline and examples.

**New world from zero?** Start with [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) (step-by-step layout, linking, deploy).

---

## 1. Design philosophy

**Data is law; the LLM is the camera.**

Write for two readers:
1. **Engine** - IDs, links, typed fields, retrievable technique text.
2. **Model** - short, concrete, testable sentences.

### Token discipline (summary)

| Field type | Relative cost | Trim order (Aggressive economy) |
|------------|---------------|--------------------------------|
| Lore / NCE chunks | High | NCE budget cap first |
| Character psychology | Medium | Prune to bullets |
| Technique descriptions | Medium | BM25 needs keywords - don't over-trim |
| Inventory / appearance | Low-Med | Gear lock - keep accurate |
| Relationships | Low | Stance one-liners |

---

## 2. Characters - complete guide

### Core fields
| Field | Purpose | Authoring tip |
|-------|---------|---------------|
| `name` | Identity | Match roster slug style |
| `appearance` | Gear lock | List visible carried gear only |
| `psychology_and_rp` | Intent/narrator | Motives, not plot summary (`personality` is the short form) |
| `speech_style` | Dialogue | Diction, length, verbal tics |
| `combat_behavior` | NPC intent pass | When they escalate, retreat |
| `base_techniques` | Lane M permissions | Library technique IDs |
| `inventory` | Runtime + prompts | Library item IDs |
| `relationships` | Social map | `name`, `stance`, `detail` |

### PC vs NPC
- **Personas** (`type: "persona"`): player shell in library; mind fields only on standalone save. Per-world mechanics in `worlds/<w>/characters/<persona_id>.json` patch. One persona slot per world.
- **NPCs / cast characters**: link library cards into worlds; world context saves mechanical deltas as `_patch` (or full override).
- PCs at play: persona id + optional borrow mechanics from a cast shell.

### Worked example - combat NPC
```json
{
  "name": "Maki Zenin",
  "speech_style": "Blunt, minimal words. No pleasantries.",
  "combat_behavior": "Closes distance immediately; prioritizes disarm.",
  "base_techniques": ["cursed_tool_mastery"],
  "appearance": "Athletic build; glasses; no cursed energy aura."
}
```

### Worked example - social NPC
Emphasize `psychology_and_rp` + `speech_style`; leave `combat_behavior` as de-escalation.

---

## 3. Worlds - complete guide

### config.json highlights
- `system_directive` - simulation contract (what the world is *about*).
- `narrator_style` - genre voice.
- `system_math` - `health_stat`, `energy_stat`, tiers, costs.
- `mechanics` / `lore` - gate techniques vs schema fields.
- `nce` - compile settings; tune `decay_rate`, `max_token_budget`.

### world.json lore
Use section keys the NCE compiler indexes. Put **keywords** in headings or first lines for activation.

### Hard rules vs lore
- **Hard rules:** always-on constraints (referee).
- **Lore:** setting truth (NCE + baseline `[1]` block).

**Decision tree:** If breaking it should **block** narration → hard rule. If it's background the model should know → lore.

### Linking
```json
"techniques": ["id_from_library"],
"items": ["item_id"],
"tracks": ["mixkit-driving-ambition-32"]
```

---

## 4. Techniques - complete guide

Structure: **ROOT** + mechanism + limitation.

- IDs: **kebab-case** (`blood-manipulation`), stable forever.
- Description: include words players will type ("domain expansion", "cursed energy").
- Costs/cooldowns in world `system_math` or technique patch.

**Anti-patterns:** vague "powerful attack"; essay-length desc; wrong ID in character grant.

---

## 5. Items

- `description` - one sentence for AI hint.
- `prompt_blurb` - even shorter trigger phrase (runtime field; `ai_hint` accepted as alias on import only).
- Stackable vs unique affects inventory commands.

---

## 6. Hard rules

Keep each rule one enforceable sentence. Example (good): "Characters cannot fly without a technique that explicitly grants flight."

Example (bad): "The world is realistic." (not enforceable)

---

## 7. Token discipline deep dive

**Default play** uses relaxed engine budgets (`TokenBudgetConfig` + NCE defaults). Dollar cost per turn on Sonnet/Groq paid tiers is usually cents or less — tight caps exist mainly for **free-tier rate limits** (Groq ~6k TPM).

Use Deploy **Token budget preset** when needed:

| Preset | When |
|--------|------|
| **Off** | Normal play on paid or local models (default) |
| **Moderate** | Lighter prompts; good for hobby API keys |
| **Aggressive** | Groq free tier — minimizes calls and context per turn |

**Structured lore beats prose dumps.** Sections in `world.json`, `world_lore.json` keys, and Architect output retrieve reliably; a 40k-word wiki in one `setting` field does not.

Test prompt size: play one turn → Diagnostics → prompt block char counts.

Optimization checklist (only if prompts are too large or lore is missing):
1. Structure lore into topical sections + entity triggers (Architect helps).
2. Remove duplicate lore in character cards.
3. Enable **Moderate** or **Aggressive** preset if you hit Groq TPM/RPM limits.
4. Lower NCE `max_token_budget` only as a last resort when prompts bloat.
5. Prune unused techniques from world link list.

---

## 8. Testing and playtesting

### First-turn checklist
- [ ] Scene loads with correct roster
- [ ] Techniques appear when mentioned (Lane M)
- [ ] HP/inventory match JSON
- [ ] NCE injects expected lore keyword

### Common failures
| Symptom | Fix |
|---------|-----|
| NPC uses wrong gear | Add to appearance/inventory |
| Technique never cited | Improve description keywords |
| Lore missing | Recompile NCE; check activation |
| Referee blocks everything | Rules too broad |

---

## 9. Anti-patterns catalog

From DATA_GUIDE:
- **Wiki character** - full plot in every field.
- **Duplicate technique text** on character + library.
- **Wrong link ID** - silent missing technique.
- **Lore in hard rules** - token waste + false blocks.
- **Forbidden gear in appearance** - narrator gear-lock confusion.

---

## 10. Reference tables

### Field → prompt injection
| Field | When `lore: true` | When mechanics on |
|-------|-------------------|-------------------|
| `world_fields` / schema | Narrator block | - |
| Techniques | Lane M | Permission gated |
| NCE chunks | `[1]` / immediate | - |
| Relationships | Social map | - |

### Slash command × world feature
| Command | Needs library item | Needs character in scene |
|---------|-------------------|--------------------------|
| `/give` | Yes | Yes (target) |
| `/damage` | No | Yes |
| `/spawn` | No | Roster entry |

---

*Storage layout and migration: see `DATA_GUIDE.md` §2. Engine behavior: `TECHNICAL_GUIDE.md`.*
