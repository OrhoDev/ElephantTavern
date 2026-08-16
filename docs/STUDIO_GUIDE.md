# Studio guide

In-app walkthrough: open Studio and click **?** in the top-right. This page is the longer written version.

**Related:** build a world from scratch → [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) · field reference → [DATA_GUIDE.md](./DATA_GUIDE.md) · quality tips → [AUTHORING_GUIDE.md](./AUTHORING_GUIDE.md)

---

## What Studio is

Studio is the authoring IDE. Edits write JSON under your data folder. Play and Home load that same catalog. Unsaved changes ask before you switch entries.

Studio restores your last non-draft selection (character, world, or library section) when you reopen it.

---

## Layout

| Area | Role |
|---|---|
| **Left catalog** | Characters, Worlds, Techniques, Items, Tracks. Search and world filters on Characters. |
| **Create chips** | New Character, Persona, World, Technique, Item, Track (same as Forge **+**). |
| **Main editor** | Form for the selected entry. Head actions: Save, Lint, Form/JSON, Import, Export. |

---

## Characters

1. **Editing context** — *Global Template* edits the shared library card. A world name saves a local patch for that world. Opening from a world can lock the context.
2. **Identity** — Portrait, name, type (`character` vs `persona`). Personas can be marked default for quick play.
3. **Appearance / Voice / Background / Dialogue** — Collapsible prose panels. First message and example dialogue live under Dialogue. World openings live on the world, not the card.
4. **Architect** — Paste notes or an https wiki/article link on the left. Fetch fills the seed so you can trim; Generate then fills prose fields (not inventory/techniques).
5. **Mechanics column** (world context) — Vitals, techniques, inventory, goals, combat when Mechanics is on for that world.
6. **World fields** — Values for the world’s character schema when Lore is on.
7. **Save** — Writes character JSON. Lint surfaces integrity issues.

**Personas** are player identities. **Characters** are cast.

---

## Worlds

Two columns:

**Left — prose and links**

- World prose + Architect suggestions
- Cast: link library characters into this world
- Techniques / items / tracks allow-lists (when Mechanics is on)
- Character schema definitions

**Right — identity and lore**

- Cover, display name, world id
- Layers (mechanics, lore retrieval)
- Narrator orders, opening line, forbidden words
- Combat terminology (mechanics)
- Locations, scenarios, lore sections
- Entity triggers and narrator examples

**Toolbar**

- **Save World** — persists config, lore, and links. If cast/lore is incomplete, Studio warns and lets you save anyway or cancel.
- **Lint** — integrity checks with one-click fixes when possible.
- **Form / JSON** — toggle raw JSON for the active layer.
- **Export / Import** — `.etw` (or zip) pack round-trip.

---

## Libraries

Techniques, items, and tracks are global. Create them in their catalog tabs, then:

- Link them on a world allow-list, and/or
- Grant them on a character (saving a character can auto-add missing ids to the world).

Play only sees what the active world allows.

---

## Suggested build order

1. World shell (id + name; layers on)
2. Lore sections (or Architect from a premise)
3. Techniques / items / tracks in libraries
4. Characters (Global Template), then link into cast
5. World fields / schema if needed
6. Lint → fix → Save
7. Play from Home (world card or character deploy)

Ashfall Crossing is the seeded full example.

---

## Tips

- Prefer Studio over hand-editing JSON unless you know the schema ([DATA_GUIDE.md](./DATA_GUIDE.md)).
- Keep Global Template lean; put world-specific overrides in a world editing context.
- Incomplete worlds can still be saved; they just may not be ready to play until cast (and usually lore) exist.
- Replay the in-app guide anytime with **?** on Studio.
