# IDEAL-SPEC: Multi-World Instancing and Asset Portability

This document defines the target design and implementation specification for ElephantTavern’s world, character, and asset layers. It resolves the trade-offs of multi-world synchronization, data porting, and character progression while maintaining the core philosophy: **Data is Law; the World is an Isolated Terrarium.**

---

## 1. The Core Philosophy: The Terrarium Multiverse

ElephantTavern operates on a **Strict Quarantine** model. There is no automatic cross-pollination of narrative or state between worlds or character DM sandboxes. 

```
       [ Global Library ] (The Platonic Templates)
       /        |       \
      /         |        \  (Instantiate / Patch)
     v          v         v
 [World A]  [World B]  [DM Sandbox] (Isolated Terrariums)
```

1. **The Global Library (`library/`):** Contains pristine, read-only baseline templates of Characters, Personas, Techniques, and Items.
2. **The World (`worlds/<world_id>/`):** An isolated, self-contained simulation. When a library character enters a world, they are instanced locally. Any changes, upgrades, or narrative relationships are strictly locked inside this world's directory or the active session's SQLite database.
3. **The Sandbox (`worlds/dm_<hash>/`):** A single-character private playroom. It remains completely isolated from the shared campaign world to prevent timeline and database pollution.

---

## 2. Character-World Delta Patching

To prevent duplicating entire 500-line character JSON files when linking them to worlds with custom schemas (e.g., adding `emotional_flaw` or `band_affiliation` [DATA_GUIDE.md]), the engine uses a **JSON Delta Patch** model.

### 2.1 The Patch File on Disk
When a character is linked to a world, their local representation on disk (`worlds/<world_id>/characters/<character_id>.json`) is saved as a patch:

```json
{
  "_link": "jack_doyle",
  "_patch": {
    "world_fields": {
      "band_affiliation": "Sex Bob-omb",
      "emotional_flaw": "Arrogant"
    },
    "base_techniques_append": ["clinical-triage"],
    "inventory_append": [
      { "id": "sorel-boots", "qty": 1 }
    ]
  }
}
```

### 2.2 Merging Logic (Hybrid JSON Patch)
At load time, the `StateManager` reads the global card and applies the local patch:
*   **Flat Fields:** Flat key-value pairs (like strings, numbers, or sub-objects in `world_fields`) are overwritten or added.
*   **Array Appends:** Array fields prefixed with `_append` (like `base_techniques_append` or `inventory_append`) are merged into the base arrays, deduplicating IDs to prevent array-overwriting bugs [1.1.2, 1.1.5].

### 2.3 Referentially Safe Cascading Deletes
To prevent "orphaned patches" when a canonical character is deleted from the global library:
1. **The Check:** When a user deletes a global character via `DELETE /api/studio/character/{id}`, the backend scans all `worlds/*/characters/*.json` for `_link: "{id}"`.
2. **The Resolve Prompt:** The UI presents two choices:
   *   **Purge:** Completely delete the local world-linked patch files.
   *   **Decouple (Freeze):** Compile the character's last merged state (Base + Patch) and save it as a fully independent, local-only character in that world, removing the link dependency.

---

## 3. World-Specific Character Progression & Exporting

While campaign progression must remain quarantined to preserve the simulation, players need a way to reward long-term character growth.

### 3.1 Persona World Instantiation
A Persona (`type: "persona"`) is a player shell with no base stats. When deployed into a world:
1. The engine automatically provisions a world-local character instance for that Persona in `worlds/<world_id>/characters/<persona_id>.json`.
2. Any stats, inventory, or techniques gained during play are written directly to this world-specific instance.

### 3.2 The "Promote to Library" Feature (World Character Export)
To allow players to save a matured, progressed version of a character (or Persona) from a campaign back into their global library:
*   **The Endpoint:** `POST /api/studio/character/promote`
*   **The Action:** The engine reads the active world-specific instance (including all accumulated state, items, and attributes from the SQLite session database) and serializes it as a brand-new, unique global character card (e.g., `library/characters/jack_pine_matured.json`).
*   **The Result:** The progressed character can now be chatted with in an isolated 1-on-1 Character DM, or deployed as a starting veteran PC in a different campaign world.

---

## 4. Asset Portability (The `.etw` Bundle)

Worlds must be fully portable and shareable without requiring manual file placement or risking missing dependency errors.

### 4.1 The Export Pipeline
Clicking "Export World" in the World Editor triggers the compilation of an ElephantTavern World Archive (`.etw`):
1. The engine zips the core `worlds/<world_id>/` directory (including `config.json` and `world.json`).
2. It crawls `config.json` and linked characters to identify all global library dependencies (techniques, items, music tracks, and character cards).
3. It bundles serialized copies of these global library assets inside a `dependencies/` folder within the ZIP archive.

### 4.2 The Import Pipeline
When importing a `.etw` file:
1. The engine extracts the world directory.
2. It processes the `dependencies/` folder:
   *   If a technique or item ID does not exist in the recipient's global library, it is safely imported.
   *   If the ID already exists, the import for that specific asset is skipped to preserve the recipient's existing global settings.
3. The world is instantly ready to deploy with zero missing-dependency errors.

---

## 5. One-Click Architect Auto-Provisioning

To prevent the user from having to manually create and link every technique or item suggested by the Architect LLM during world generation:

```
[Prose Input] 
    ↓ (Run Analyst)
[Architect JSON Output] (Suggested Techniques/Items)
    ↓ (Checkbox Approval UI)
[Click: Provision Assets] 
    ↓
1. Creates JSON files in library/
2. Links IDs to world config.json
```

1. **The UI:** The "Analyst Results" panel renders the suggested techniques and items as an interactive checklist.
2. **The Action:** Clicking **"Provision Assets & Link"** calls `/api/studio/provision_assets`.
3. **The Execution:** The backend automatically generates the formatted `.json` files in `library/techniques.json` and `library/items.json` and appends their IDs directly to the world's config allow-lists.

---

## 6. Pre-Flight Integrity Checks (The Studio Linter)

To eliminate runtime silent failures, the Studio World Editor includes an automated validation system.

### 6.1 Validation Rules
On save, or upon manual trigger, the linter checks the following constraints:
*   **Entity Resolution:** Every ID in `config.techniques` and `config.items` must resolve to an existing global library file.
*   **Character Alignment:** Every technique listed in a linked character's `base_techniques` or item in their `inventory` must be registered in the world's allow-lists.
*   **Schema Verification:** Custom world `character_schema` fields on linked characters must match the defined types (number, string, text) in `config.json`.

### 6.2 The UI Warnings
Any failures are flagged directly on the character cards or configuration tabs with high-contrast warning tooltips explaining the mismatch, preventing broken deployments before they start.