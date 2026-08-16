# ElephantTavern — Authoring Guide

Quality tips for writing characters and worlds that work well with the engine. For **step-by-step world creation**, see [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md). For **field reference and file layout**, see [DATA_GUIDE.md](./DATA_GUIDE.md).

---

## 1. Character Authoring

Characters live in the **global library** at `library/characters/<id>.json` (one file per ID). Worlds reference them via stubs in `worlds/<world_id>/characters/<id>.json` (typically `{"_link": "<library_char_id>"}`) or full local overrides. Legacy monolithic `characters.json` files are still read but migrate to per-file layout automatically.

### Standard Fields
* **`name`**: Display name.
* **`appearance`**: Physical description.
* **`personality` / `psychology_and_rp`**: Internal motivations and mental state.
* **`speech_style`**: Instructions on how the character speaks (e.g., "Terse, uses slang, rarely uses contractions").
* **`goals`**: List of current objectives.
* **`enemies`**: List of character names they are hostile toward.
* **`inventory`**: List of items. *Crucial for the "Gear Lock" rule — the narrator will only use items listed here.*

### Dialogue Examples
Use `mes_example`, `example_dialogue`, or `dialogue_templates` to provide speaking samples. The narrator prompt builds a `<voice_reference>` block using these examples. 
* **Important:** These are style guides, not scripts. The LLM is instructed *never* to copy these lines verbatim into the simulation.
* **Placeholders:** You can use `{user}` and `{character}` (or `{{user}}`/`{{char}}`) in your templates. These are automatically expanded at prompt-build time.

### State & Mechanics
The `state` object controls dynamic mechanics:
```json
"state": {
    "stats": {
        "hp": 100,
        "max_hp": 100,
        "energy": 50,
        "max_energy": 50
    },
    "conditions": [],
    "status_effects": {},
    "unlocked_techniques": []
}
```

---

## 2. World Authoring

Worlds live in `worlds/<world_id>/`. A bundle consists of:

### `config.json`
Defines the simulation rules, UI elements, and terminology.
* `system_directive`: Narrator orders — simulation contract and prose voice (e.g., "You are a dark fantasy simulation...").
* `narrator_style`: Legacy. Folded into `system_directive` at play time.
* `system_math`: Defines the resource labels (e.g., "HP", "Mana") and max values.
* `nce`: Configures the Narrative Context Engine's token budget and decay rate.
* `techniques` / `items`: ID lists linking library entries into this world.

### `world.json`
Contains the structural setting rules. The LLM receives this block verbatim under `[1] STATIC WORLD STATE`.
Keep it concise to preserve context budget.

### Techniques & items
Global definitions live in `library/techniques.json` and `library/items.json`. Worlds may patch them in `worlds/<id>/techniques.json` and `items.json`, or reference library IDs from `config.json`.
```json
{
  "Fireball": "A tier 2 blast of fire. Costs 10 Mana. Cooldown: 1 turn."
}
```
* **Enforcement:** If a player tries to use a technique not listed here or not in their unlocked list, the action is blocked by the engine ("ACCESS DENIED").

---

## 3. Character DM Sandbox

When opening a character in "DM Chat" from the Studio, ElephantTavern creates a throwaway world called `dm_<id>`.
* **Forking:** The character card, kit, and lorebook are copied into `dm_<id>`. Occupancy and shared Lane R stay off.
* **Lore Accumulation:** The Analyst runs on DM chats, but facts are written to the sandbox's `world.json` `sections` map (keys like `t12_lore_0`), *not* the global database.
* **Isolation, not a lighter mode:** Inventory, techniques, and rules stay on unless you turn them off under character Deploy → Advanced.

---

## 4. Prompt Engineering for the Engine

ElephantTavern uses a highly structured prompt to prevent LLM hallucinations. When writing character or world definitions, keep these Engine Rules in mind:

1. **Gear Lock**: Do not write character descriptions holding items unless they are in the `inventory` array. The LLM is strictly told to only use allowed items.
2. **Defeated State**: If an NPC reaches `hp: 0`, they are marked "Incapacitated". The LLM is instructed: "DOWN - must NOT speak or take voluntary actions."
3. **Kinetic Prose**: ElephantTavern's default style constraint explicitly forbids comic-book sound effects (like `*CRASH*`) and SI units. Write physical descriptions sensually rather than statistically.
4. **Social Map**: Hostile NPC relations are injected. Small-talk will not work on enemies. Write `enemies` lists carefully.
