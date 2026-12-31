/** Helpers for pasting author JSON into Studio world editor. */

import { entriesObjectFromJson } from './jsonBulk';

/** Merge legacy `system_directive` + `narrator_style` into one narrator-orders string. */
export function joinNarratorBrief(directive, style) {
    const parts = [];
    const seen = new Set();
    for (const raw of [directive, style]) {
        const text = String(raw || '').trim();
        if (!text || seen.has(text)) continue;
        seen.add(text);
        parts.push(text);
    }
    return parts.join('\n\n');
}

export function normalizeCharacterSchemaRows(raw) {
    if (Array.isArray(raw)) {
        return raw
            .filter((r) => r && String(r.name || '').trim())
            .map((r) => ({
                name: String(r.name).trim(),
                type: String(r.type || 'text').trim(),
                values: Array.isArray(r.values) ? r.values : [],
            }));
    }
    if (raw && typeof raw === 'object') {
        return Object.entries(raw).map(([name, type]) => ({
            name,
            type: String(type || 'text').replace(/^string$/i, 'text'),
            values: [],
        }));
    }
    return [];
}

/** True if object looks like config.json (not world lore). */
export function isConfigJson(obj) {
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
    return Boolean(
        obj.system_directive
        || obj.narrator_style
        || obj.system_math
        || obj.nce
        || obj.terminology
        || Array.isArray(obj.forbidden_words)
        || typeof obj.mechanics === 'boolean'
        || obj.world_name,
    );
}

/** True if object looks like world.json lore sections. */
export function isLoreJson(obj) {
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
    const keys = Object.keys(obj);
    if (!keys.length) return false;
    if (isConfigJson(obj) && !keys.some((k) => ['setting', 'factions', 'physics', 'locations'].includes(k))) {
        return false;
    }
    return keys.every((k) => typeof obj[k] === 'string' || obj[k] == null);
}

export function loreSectionsFromJson(obj) {
    const skip = new Set(['intro_message']);
    return Object.entries(obj || {})
        .filter(([k, v]) => !skip.has(k) && typeof v === 'string' && v.trim())
        .map(([key, text]) => ({ key, text }));
}

/** Fallback key order when the model returns lore_chunks[] only - keep in sync with engine/studio_analyst.py */
export const PRESET_LORE_KEYS = [
    'setting',
    'factions',
    'physics',
    'physics_and_combat',
    'combat',
];

/** Lore keys that belong in structured editors, not prose lore sections. */
export const DEPRECATED_LORE_SECTION_KEYS = new Set(['locations', 'items_and_inventory']);

function normalizeSectionKey(key) {
    return String(key || '')
        .trim()
        .toLowerCase()
        .replace(/\s+/g, '_')
        .replace(/[^\p{L}\p{N}_]/gu, '');
}

const DISALLOWED_LORE_KEYS = new Set(['subspace', 'the_glow']);

/** Fold disallowed lore keys into physics / rules sections. */
export function sanitizeLoreSections(rows) {
    const extras = [];
    const cleaned = [];
    for (const row of rows || []) {
        const k = normalizeSectionKey(row.key);
        const text = String(row.text || '').trim();
        if (!k || !text) continue;
        if (DISALLOWED_LORE_KEYS.has(k)) {
            extras.push(text);
        } else if (DEPRECATED_LORE_SECTION_KEYS.has(k)) {
            continue;
        } else {
            cleaned.push({ key: k, text });
        }
    }
    if (!extras.length) return cleaned;
    const merged = extras.join('\n\n');
    const physicsIdx = cleaned.findIndex((r) => ['physics', 'physics_and_combat', 'combat'].includes(r.key));
    if (physicsIdx >= 0) {
        const body = cleaned[physicsIdx].text;
        cleaned[physicsIdx] = {
            key: cleaned[physicsIdx].key,
            text: body ? `${body}\n\n${merged}` : merged,
        };
        return cleaned;
    }
    return [...cleaned, { key: 'physics', text: merged }];
}

/** Merge analyst lore into existing section rows (incoming overwrites same key). */
export function mergeLoreSectionRows(existing, incoming) {
    const map = new Map();
    for (const row of existing || []) {
        const k = normalizeSectionKey(row.key);
        if (k) map.set(k, String(row.text || ''));
    }
    for (const row of incoming || []) {
        const k = normalizeSectionKey(row.key);
        if (k) map.set(k, String(row.text || ''));
    }
    return Array.from(map.entries()).map(([key, text]) => ({ key, text }));
}

/** Normalize POST /api/studio/analyst/world response into { key, text } rows. */
export function loreSectionsFromAnalyst(d) {
    const rows = [];
    const seen = new Set();
    const add = (key, text) => {
        const k = normalizeSectionKey(key);
        const body = String(text || '').trim();
        if (!k || !body || seen.has(k)) return;
        seen.add(k);
        rows.push({ key: k, text: body });
    };

    if (Array.isArray(d?.lore_sections)) {
        for (const it of d.lore_sections) {
            if (typeof it === 'string') add(`section_${rows.length}`, it);
            else if (it && typeof it === 'object') add(it.key || it.id, it.text || it.body);
        }
    }
    if (!rows.length && Array.isArray(d?.lore_chunks)) {
        d.lore_chunks.forEach((chunk, i) => {
            if (chunk && typeof chunk === 'object') add(chunk.key || chunk.id, chunk.text || chunk.body);
            else {
                const preset = PRESET_LORE_KEYS[i] || `section_${i}`;
                add(preset, chunk);
            }
        });
    }
    return sanitizeLoreSections(rows);
}

/** Normalize POST /api/studio/analyst/world world_draft into a stable shape. */
export function worldDraftFromAnalyst(d) {
    const wd = d?.world_draft;
    if (!wd || typeof wd !== 'object') return null;
    const term = wd.terminology && typeof wd.terminology === 'object' ? wd.terminology : {};
    const sm = wd.system_math && typeof wd.system_math === 'object' ? wd.system_math : {};
    return {
        suggested_world_name: String(wd.suggested_world_name || wd.world_name || '').trim(),
        intro_message: String(wd.intro_message || '').trim(),
        system_directive: String(wd.system_directive || '').trim(),
        narrator_style: String(wd.narrator_style || '').trim(),
        forbidden_words: Array.isArray(wd.forbidden_words)
            ? wd.forbidden_words.map((x) => String(x).trim()).filter(Boolean)
            : [],
        terminology: {
            magic_system: String(term.magic_system || '').trim(),
            ultimate_move: String(term.ultimate_move || '').trim(),
            energy: String(term.energy || '').trim(),
        },
        mechanics: wd.mechanics !== false,
        lore: wd.lore !== false,
        system_math: {
            health_stat: String(sm.health_stat || 'HP').trim() || 'HP',
            energy_stat: String(sm.energy_stat || 'Energy').trim() || 'Energy',
            base_max_health: Number(sm.base_max_health) || 100,
            base_max_energy: Number(sm.base_max_energy) || 100,
            ability_tiers: Array.isArray(sm.ability_tiers)
                ? sm.ability_tiers.map((t) => {
                    let triggers = t?.triggers;
                    if (typeof triggers === 'string') {
                        triggers = triggers.split(',').map((x) => x.trim()).filter(Boolean);
                    } else if (!Array.isArray(triggers)) {
                        triggers = [];
                    }
                    return {
                        name: String(t?.name || 'Standard'),
                        triggers,
                        cost: Number(t?.cost) || 0,
                        cooldown: Number(t?.cooldown) || 0,
                    };
                })
                : [],
        },
    };
}

export function worldDraftHasContent(draft) {
    if (!draft) return false;
    return Boolean(
        draft.intro_message
        || draft.system_directive
        || draft.narrator_style
        || (draft.forbidden_words && draft.forbidden_words.length)
        || Object.values(draft.terminology || {}).some((v) => String(v).trim())
        || draft.system_math?.health_stat
        || draft.system_math?.energy_stat
        || (draft.system_math?.ability_tiers?.length),
    );
}

/** Merge analyst schema suggestions into existing rows (skip duplicate names). */
export function mergeSchemaSuggestions(existingRows, suggestions) {
    const names = new Set((existingRows || []).map((r) => String(r.name || '').toLowerCase()));
    const added = [];
    for (const s of suggestions || []) {
        const name = String(s?.name || '').trim();
        if (!name) continue;
        const key = name.toLowerCase();
        if (names.has(key)) continue;
        names.add(key);
        added.push({
            name,
            type: String(s.type || 'text').trim(),
            values: Array.isArray(s.values) ? s.values : [],
        });
    }
    return [...(existingRows || []), ...added];
}

/** Merge analyst world_draft into current simulation form state. */
/** Compile technique suggestion fields into plain description (no ROOT labels). */
export function compileTechniqueDescription(row) {
    if (!row || typeof row !== 'object') return '';
    const stripLabels = (text) => String(text || '')
        .replace(/\b(?:ROOT\.|MECHANISM:|OUTPUT:|LIMITATION:)\s*/gi, '')
        .replace(/\s+/g, ' ')
        .trim();
    const asSentence = (text) => {
        const s = stripLabels(text);
        if (!s) return '';
        return /[.!?]$/.test(s) ? s : `${s}.`;
    };
    const existing = stripLabels(row.description);
    if (existing) return existing;
    const parts = [];
    for (const key of ['root_concept', 'mechanism', 'output', 'limitation']) {
        const s = asSentence(row[key]);
        if (s) parts.push(s);
    }
    if (parts.length) return parts.join(' ');
    return asSentence(row.cost);
}

/** Normalize architect technique suggestion for display / provision payloads. */
export function normalizeLocationSuggestion(raw) {
    if (typeof raw === 'string') {
        const name = String(raw || '').trim();
        return name ? { name, parent: '', description: '' } : null;
    }
    if (!raw || typeof raw !== 'object') return null;
    const name = String(raw.name || '').trim();
    if (!name) return null;
    return {
        name,
        parent: String(raw.parent || '').trim(),
        description: String(raw.description || '').trim(),
    };
}

export function normalizeCharacterSuggestion(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const name = String(raw.name || '').trim();
    if (!name) return null;
    return {
        name,
        pronouns: String(raw.pronouns || '').trim(),
        appearance: String(raw.appearance || '').trim(),
        personality: String(raw.personality || '').trim(),
        speaking_style: String(raw.speaking_style || '').trim(),
        background: String(raw.background || '').trim(),
    };
}

export function normalizeTechniqueSuggestion(raw) {
    if (typeof raw === 'string') {
        const name = String(raw || '').trim();
        return name
            ? { id: '', name, description: '', cost: '', requirements: '', tags: [] }
            : null;
    }
    if (!raw || typeof raw !== 'object') return null;
    const name = String(raw.name || raw.id || '').trim();
    if (!name) return null;
    return {
        id: String(raw.id || '').trim(),
        name,
        root_concept: String(raw.root_concept || '').trim(),
        mechanism: String(raw.mechanism || '').trim(),
        output: String(raw.output || '').trim(),
        limitation: String(raw.limitation || '').trim(),
        description: String(raw.description || '').trim(),
        cost: String(raw.cost || '').trim(),
        requirements: String(raw.requirements || '').trim(),
        tags: Array.isArray(raw.tags) ? raw.tags.map((t) => String(t).trim()).filter(Boolean) : [],
    };
}

/** Normalize architect item suggestion for display / provision payloads. */
export function normalizeItemSuggestion(raw) {
    if (typeof raw === 'string') {
        const name = String(raw || '').trim();
        return name
            ? {
                id: '',
                name,
                description: '',
                prompt_blurb: '',
                slot: '',
                effects: '',
                tags: [],
                stackable: true,
                default_qty: 1,
            }
            : null;
    }
    if (!raw || typeof raw !== 'object') return null;
    const name = String(raw.name || raw.id || '').trim();
    if (!name) return null;
    return {
        id: String(raw.id || '').trim(),
        name,
        description: String(raw.description || '').trim(),
        prompt_blurb: String(raw.prompt_blurb || raw.ai_hint || '').trim(),
        slot: String(raw.slot || '').trim(),
        effects: String(raw.effects || '').trim(),
        tags: Array.isArray(raw.tags) ? raw.tags.map((t) => String(t).trim()).filter(Boolean) : [],
        stackable: raw.stackable !== false,
        default_qty: Number(raw.default_qty) > 0 ? Number(raw.default_qty) : 1,
    };
}

const TECHNIQUE_PATCH_KEYS = new Set(['description', 'cost', 'requirements', 'tags']);
const ITEM_PATCH_KEYS = new Set(['description', 'prompt_blurb', 'slot', 'effects', 'tags', 'stackable', 'default_qty']);

function catalogEntryKeys(entry) {
    return Object.keys(entry || {}).filter((k) => k !== 'id' && k !== 'used_by');
}

/** True when a catalog entry is a sparse world patch, not a full library definition. */
export function isSparseCatalogPatchEntry(entry, patchKeys) {
    if (typeof entry === 'string') return true;
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return false;
    const keys = catalogEntryKeys(entry);
    if (!keys.length) return true;

    if (['root_concept', 'mechanism', 'output', 'limitation'].some((k) => String(entry[k] || '').trim())) {
        return false;
    }

    const desc = String(entry.description || '');
    if (desc.length > 80) {
        return false;
    }

    if (String(entry.prompt_blurb || '').trim() && keys.includes('name')) return false;
    if (String(entry.slot || '').trim() && String(entry.effects || '').trim()) return false;

    return keys.every((k) => patchKeys.has(k) || k === 'name');
}

/** Normalize techniques.json / items.json patch blobs (object or array). */
export function normalizePatchEntries(parsed) {
    if (typeof parsed === 'string') {
        const s = parsed.trim();
        return s ? { _inline: { description: s } } : {};
    }
    if (Array.isArray(parsed)) {
        const out = {};
        for (const item of parsed) {
            if (!item || typeof item !== 'object' || Array.isArray(item)) continue;
            const kid = String(item.id || '').trim();
            if (kid) out[kid] = { ...item };
        }
        return out;
    }
    if (parsed && typeof parsed === 'object') {
        const out = {};
        for (const [key, val] of Object.entries(parsed)) {
            const kid = String(key).trim();
            if (!kid) continue;
            if (typeof val === 'string') {
                out[kid] = val.trim() ? { description: val.trim() } : {};
            } else if (val && typeof val === 'object' && !Array.isArray(val)) {
                out[kid] = { ...val };
            } else if (val != null && String(val).trim()) {
                out[kid] = { description: String(val).trim() };
            } else {
                out[kid] = {};
            }
        }
        return out;
    }
    throw new Error('Expected JSON object or array of patch entries');
}

function stripEmptyPatchFields(entry) {
    const out = {};
    for (const [key, val] of Object.entries(entry || {})) {
        if (key === 'id' || key === 'used_by' || key === 'name') continue;
        if (val == null) continue;
        if (typeof val === 'string' && !val.trim()) continue;
        if (Array.isArray(val) && !val.length) continue;
        if (typeof val === 'object' && !Array.isArray(val) && !Object.keys(val).length) continue;
        out[key] = val;
    }
    return out;
}

/** Merge incoming technique/item patches into a draft map (client-side). */
export function mergePatchDraft(current, parsed) {
    const entries = normalizePatchEntries(parsed);
    const next = { ...(current && typeof current === 'object' ? current : {}) };
    for (const [kid, patch] of Object.entries(entries)) {
        const cleaned = stripEmptyPatchFields(patch);
        if (!Object.keys(cleaned).length) {
            delete next[kid];
        } else {
            next[kid] = { ...(next[kid] || {}), ...cleaned };
        }
    }
    return next;
}

/** Classify technique JSON paste into patches, library catalog, or provision rows. */
export function splitTechniqueJsonImport(parsed) {
    if (isTechniquePatchPayload(parsed)) {
        return {
            patches: normalizePatchEntries(parsed),
            catalog: null,
            provision: [],
        };
    }
    if (Array.isArray(parsed)) {
        const provision = catalogProvisionListFromJson(parsed, 'technique');
        if (!provision.length) throw new Error('No technique entries found in JSON array');
        return { patches: null, catalog: null, provision };
    }
    const catalog = catalogLibraryEntriesFromJson(parsed);
    const ids = Object.keys(catalog);
    if (!ids.length) {
        throw new Error('No technique entries found. Use patches, a catalog object, or an array.');
    }
    return { patches: null, catalog, provision: [] };
}

/** Classify item JSON paste into patches, library catalog, or provision rows. */
export function splitItemJsonImport(parsed) {
    if (isItemPatchPayload(parsed)) {
        return {
            patches: normalizePatchEntries(parsed),
            catalog: null,
            provision: [],
        };
    }
    if (Array.isArray(parsed)) {
        const provision = catalogProvisionListFromJson(parsed, 'item');
        if (!provision.length) throw new Error('No item entries found in JSON array');
        return { patches: null, catalog: null, provision };
    }
    const catalog = catalogLibraryEntriesFromJson(parsed);
    const ids = Object.keys(catalog);
    if (!ids.length) {
        throw new Error('No item entries found. Use patches, a catalog object, or an array.');
    }
    return { patches: null, catalog, provision: [] };
}

/** Apply technique JSON to draft state (pure — safe to run before save). */
export function resolveTechniqueJsonDraft(state, parsed) {
    const { patches, catalog, provision } = splitTechniqueJsonImport(parsed);
    const next = {
        techniquePatches: state.techniquePatches,
        pendingTechniqueCatalog: state.pendingTechniqueCatalog,
        pendingTechniqueProvision: state.pendingTechniqueProvision,
        techniqueIds: [...(state.techniqueIds || [])],
        enableMechanics: Boolean(state.enableMechanics),
    };
    if (patches) {
        next.techniquePatches = mergePatchDraft(state.techniquePatches, patches);
        for (const id of Object.keys(patches)) {
            if (!next.techniqueIds.includes(id)) next.techniqueIds.push(id);
        }
    }
    if (catalog && Object.keys(catalog).length) {
        next.pendingTechniqueCatalog = { ...state.pendingTechniqueCatalog, ...catalog };
        for (const id of Object.keys(catalog)) {
            if (!next.techniqueIds.includes(id)) next.techniqueIds.push(id);
        }
    }
    if (provision.length) {
        next.pendingTechniqueProvision = [...state.pendingTechniqueProvision, ...provision];
        for (const row of provision) {
            const id = String(row.id || row.name || '').trim();
            if (id && !next.techniqueIds.includes(id)) next.techniqueIds.push(id);
        }
    }
    if (patches || (catalog && Object.keys(catalog).length) || provision.length) {
        next.enableMechanics = true;
    }
    return next;
}

/** Apply item JSON to draft state (pure — safe to run before save). */
export function resolveItemJsonDraft(state, parsed) {
    const { patches, catalog, provision } = splitItemJsonImport(parsed);
    const next = {
        itemPatches: state.itemPatches,
        pendingItemCatalog: state.pendingItemCatalog,
        pendingItemProvision: state.pendingItemProvision,
        itemIds: [...(state.itemIds || [])],
        enableMechanics: Boolean(state.enableMechanics),
    };
    if (patches) {
        next.itemPatches = mergePatchDraft(state.itemPatches, patches);
        for (const id of Object.keys(patches)) {
            if (!next.itemIds.includes(id)) next.itemIds.push(id);
        }
    }
    if (catalog && Object.keys(catalog).length) {
        next.pendingItemCatalog = { ...state.pendingItemCatalog, ...catalog };
        for (const id of Object.keys(catalog)) {
            if (!next.itemIds.includes(id)) next.itemIds.push(id);
        }
    }
    if (provision.length) {
        next.pendingItemProvision = [...state.pendingItemProvision, ...provision];
        for (const row of provision) {
            const id = String(row.id || row.name || '').trim();
            if (id && !next.itemIds.includes(id)) next.itemIds.push(id);
        }
    }
    if (patches || (catalog && Object.keys(catalog).length) || provision.length) {
        next.enableMechanics = true;
    }
    return next;
}

/** Detect world-local patch JSON (not full technique definitions). */
export function isTechniquePatchPayload(parsed) {
    if (Array.isArray(parsed)) {
        return parsed.length > 0 && parsed.every((item) => {
            if (!item || typeof item !== 'object' || Array.isArray(item)) return false;
            const id = String(item.id || '').trim();
            return Boolean(id) && isSparseCatalogPatchEntry(item, TECHNIQUE_PATCH_KEYS);
        });
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return false;
    return Object.entries(parsed).every(([, val]) => isSparseCatalogPatchEntry(val, TECHNIQUE_PATCH_KEYS));
}

/** Detect world-local patch JSON (not full item definitions). */
export function isItemPatchPayload(parsed) {
    if (Array.isArray(parsed)) {
        return parsed.length > 0 && parsed.every((item) => {
            if (!item || typeof item !== 'object' || Array.isArray(item)) return false;
            const id = String(item.id || '').trim();
            return Boolean(id) && isSparseCatalogPatchEntry(item, ITEM_PATCH_KEYS);
        });
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return false;
    return Object.entries(parsed).every(([, val]) => isSparseCatalogPatchEntry(val, ITEM_PATCH_KEYS));
}

/** Architect-style rows for provision_assets (array or full keyed catalog). */
export function catalogProvisionListFromJson(parsed, kind = 'technique') {
    const patchKeys = kind === 'item' ? ITEM_PATCH_KEYS : TECHNIQUE_PATCH_KEYS;
    const normalize = kind === 'item' ? normalizeItemSuggestion : normalizeTechniqueSuggestion;

    if (Array.isArray(parsed)) {
        return parsed.map((raw) => normalize(raw)).filter(Boolean);
    }
    if (parsed && typeof parsed === 'object') {
        return Object.entries(parsed)
            .map(([key, raw]) => {
                const entry = typeof raw === 'string' ? { description: raw } : raw;
                if (!entry || typeof entry !== 'object' || isSparseCatalogPatchEntry(entry, patchKeys)) return null;
                const withId = { ...entry, id: String(entry.id || key).trim() };
                return normalize(withId);
            })
            .filter(Boolean);
    }
    return [];
}

/** library/techniques.json or library/items.json shaped import blob. */
export function catalogLibraryEntriesFromJson(parsed) {
    const obj = entriesObjectFromJson(parsed);
    const out = {};
    for (const [key, val] of Object.entries(obj)) {
        if (!val || typeof val !== 'object' || Array.isArray(val)) continue;
        const id = String(val.id || key).trim();
        if (!id) continue;
        out[id] = { ...val, id };
    }
    return out;
}

export function applyWorldDraftToSimulation(currentSim, draft) {
    if (!draft) return currentSim;
    const sm = draft.system_math || {};
    const term = draft.terminology || {};
    return {
        ...currentSim,
        systemDirective: joinNarratorBrief(draft.system_directive, draft.narrator_style)
            || currentSim.systemDirective,
        forbiddenWords: draft.forbidden_words?.length
            ? draft.forbidden_words.map((x) => String(x).trim()).filter(Boolean).join(', ')
            : currentSim.forbiddenWords,
        terminology: {
            ...currentSim.terminology,
            ...(term.magic_system ? { magic_system: term.magic_system } : {}),
            ...(term.ultimate_move ? { ultimate_move: term.ultimate_move } : {}),
            ...(term.energy ? { energy: term.energy } : {}),
        },
        healthStat: sm.health_stat || currentSim.healthStat,
        energyStat: sm.energy_stat || currentSim.energyStat,
        baseMaxHealth: sm.base_max_health ?? currentSim.baseMaxHealth,
        baseMaxEnergy: sm.base_max_energy ?? currentSim.baseMaxEnergy,
        abilityTiers: sm.ability_tiers?.length
            ? sm.ability_tiers.map((t) => ({
                name: String(t.name || 'Standard'),
                triggers: Array.isArray(t.triggers) ? t.triggers : [],
                cost: Number(t.cost) || 0,
                cooldown: Number(t.cooldown) || 0,
            }))
            : currentSim.abilityTiers,
    };
}

/** True when object looks like a multi-file wiki conversion bundle. */
export function isWorldBundleJson(obj) {
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
    const keys = Object.keys(obj);
    if (!keys.length) return false;
    const bundleKeys = [
        'config',
        'world',
        'world_rules',
        'world_lore',
        'universe',
        'characters',
        'technique_patches',
        'item_patches',
    ];
    if (bundleKeys.some((k) => k in obj)) return true;
    return isConfigJson(obj) && isLoreJson(obj);
}

export async function postWorldJsonLayer(base, layer, worldId, data) {
    const routes = {
        world_lore: 'world-lore',
        universe: 'universe',
    };
    const path = routes[layer];
    if (!path) throw new Error(`Unknown layer: ${layer}`);
    const res = await fetch(`${base.replace(/\/$/, '')}/api/studio/world/${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ world_id: worldId, data }),
    });
    if (!res.ok) {
        let detail = await res.text();
        try {
            const j = JSON.parse(detail);
            detail = typeof j.detail === 'string' ? j.detail : detail;
        } catch { /* */ }
        throw new Error(detail || `Save failed (${res.status})`);
    }
    return res.json();
}

/** Starter JSON shown as textarea placeholders when there is no saved data yet. */
export const WORLD_JSON_EXAMPLES = {
    config: `{
  "world_name": "My World",
  "system_directive": "You simulate this world. Track HP, energy, inventory, and consequences. Grounded sensory prose. Short sentences under pressure.",
  "narrator_style": "",
  "mechanics": true,
  "lore": true,
  "terminology": {
    "magic_system": "Abilities",
    "ultimate_move": "Ultimate"
  },
  "system_math": {
    "health_stat": "HP",
    "energy_stat": "Energy",
    "base_max_health": 100,
    "base_max_energy": 100
  }
}`,
    world: `{
  "intro_message": "You arrive at the edge of town.",
  "setting": "Your premise: where we are, the tone, names of major factions and places.",
  "factions": "1. First faction - role in the world.\\n2. Second faction - what they want.",
  "physics": "Combat rules, injuries, death, anything the model must enforce."
}`,
    world_lore: `{
  "entries": [
    {
      "id": "lore:ember_market",
      "keys": ["ember market", "the market"],
      "content": "Open-air stalls. Guild officers patrol at noon."
    }
  ]
}`,
    schema: `[
  { "name": "guild_standing", "type": "enum", "values": ["none", "provisional", "member", "officer", "exile"] },
  { "name": "caravan_role", "type": "text", "values": [] }
]`,
    technique_patches: `{
  "smoke-step": {
    "description": "Campaign-specific override for this technique."
  }
}`,
    item_patches: `{
  "healing-potion": {
    "prompt_blurb": "World-specific hint when the item appears in play."
  }
}`,
    locations: `[
  {
    "id": "crossing_gate",
    "name": "Crossing Gate",
    "parent": "",
    "description": "Toll booths and Guild scribes.",
    "held_by": "Ash Guild",
    "house_rules": "No blade past the booths without a chit.",
    "after_dark": "The gate shuts and the bell-ringer takes bribes.",
    "leads_to": [{ "to": "Ember Market", "how": "ten minutes down the ramp" }]
  }
]`,
    scenarios: `[
  {
    "title": "Ash Arrives",
    "first_message": "Ash drifts over the crossing. Someone is arguing about tolls at the gate.",
    "context": "Night has not settled. Toll lines are restless; Guild and Free Company both want the first word.",
    "location": "Crossing Gate",
    "characters": ["Guild Officer Kesh"]
  }
]`,
    factions: `[
  {
    "name": "Ash Guild",
    "description": "Runs the tolls and sells licenses.",
    "goals": "Keep every road through the crossing under its seal.",
    "members": ["Guild Officer Kesh"],
    "allies": [],
    "enemies": ["Cinder Church"]
  }
]`,
    storylines: `[
  {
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
]`,
    secrets: `[
  {
    "id": "mira_ash_lung",
    "body": "Mira's brother has ash-lung; she hides it from the Guild.",
    "audiences": ["Mira Ashford"]
  }
]`,
    hard_rules: `[
  {
    "id": "no-flight",
    "text": "Characters cannot fly unless a technique grants flight."
  },
  {
    "text": "Death is permanent; no resurrection without a named rite."
  }
]`,
};

/** Pretty-print saved data for the JSON editor, or empty string when nothing to show. */
export function jsonEditorValue(data) {
    if (data != null && typeof data === 'object' && !Array.isArray(data)) {
        const keys = Object.keys(data);
        const hasContent = keys.some((k) => {
            const v = data[k];
            if (v == null) return false;
            if (typeof v === 'string') return v.trim().length > 0;
            if (Array.isArray(v)) return v.length > 0;
            if (typeof v === 'object') return Object.keys(v).length > 0;
            return true;
        });
        if (hasContent) return JSON.stringify(data, null, 2);
    }
    if (Array.isArray(data) && data.length > 0) {
        return JSON.stringify(data, null, 2);
    }
    return '';
}

const CONFIG_IMPORT_KEYS = new Set([
    'world_name',
    'system_directive',
    'narrator_style',
    'mechanics',
    'lore',
    'forbidden_words',
    'terminology',
    'system_math',
    'nce',
    'rag',
    'ui_config',
    'system_runtime',
    'character_schema',
    'techniques',
    'items',
    'tracks',
    'hard_rules',
]);

/** Validate config.json paste - returns error string or null if OK. */
export function validateConfigImport(parsed) {
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return 'Expected a JSON object.';
    }
    const hasConfigKey = Object.keys(parsed).some((k) => CONFIG_IMPORT_KEYS.has(k));
    const loreRows = loreSectionsFromJson(parsed);
    if (!hasConfigKey) {
        if (loreRows.length) {
            return 'That looks like world.json - use the world.json button instead.';
        }
        if (!Object.keys(parsed).length) {
            return null;
        }
        return 'No config fields found (world_name, system_directive, system_math, ...).';
    }
    return null;
}

/** Validate world.json paste - returns error string or null if OK. */
export function validateLoreImport(parsed) {
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return 'Expected a JSON object.';
    }
    const rows = loreSectionsFromJson(parsed);
    const hasIntro = typeof parsed.intro_message === 'string' && parsed.intro_message.trim();
    if (!rows.length && !hasIntro) {
        if (!Object.keys(parsed).length) return null;
        return 'No lore sections - use string keys like setting, factions, physics.';
    }
    return null;
}

/** What an `.etw` import did where this library already had an entry with the same id. */
export function worldImportNotice(result) {
    const parts = [`Imported world "${result?.world_id}".`];
    const copies = result?.world_copies || [];
    if (copies.length) {
        parts.push(`You have your own version of ${copies.join(', ')}. Yours is unchanged; this world uses the one it came with.`);
    }
    const kept = Object.values(result?.kept || {}).flat();
    if (kept.length) {
        parts.push(`Kept your own version of ${kept.join(', ')}. This world uses yours too.`);
    }
    return parts.join(' ');
}
