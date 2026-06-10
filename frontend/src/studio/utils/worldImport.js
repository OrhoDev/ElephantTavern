/** Helpers for pasting author JSON into Studio world editor. */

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
    'locations',
    'items_and_inventory',
];

function normalizeSectionKey(key) {
    return String(key || '')
        .trim()
        .toLowerCase()
        .replace(/\s+/g, '_')
        .replace(/[^a-z0-9_]/g, '');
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
/** Deterministic ROOT/MECHANISM/OUTPUT/LIMITATION compile (mirrors engine compile_technique_description). */
export function compileTechniqueDescription(row) {
    if (!row || typeof row !== 'object') return '';
    const existing = String(row.description || '').trim();
    if (existing && /ROOT\./i.test(existing) && /MECHANISM:/i.test(existing)) {
        return existing;
    }
    const parts = [];
    const root = String(row.root_concept || '').trim();
    const mechanism = String(row.mechanism || '').trim();
    const output = String(row.output || '').trim();
    const limitation = String(row.limitation || '').trim();
    const cost = String(row.cost || '').trim();
    if (root) {
        parts.push(`ROOT. ${root}`);
    } else if (row.name) {
        parts.push(`ROOT. ${row.name}.`);
    }
    if (mechanism) parts.push(`MECHANISM: ${mechanism}`);
    if (output) parts.push(`OUTPUT: ${output}`);
    const lim = limitation || (cost ? `${cost}.` : '');
    if (lim) {
        parts.push(lim.toUpperCase().startsWith('LIMITATION:') ? lim : `LIMITATION: ${lim}`);
    }
    return parts.join(' ');
}

/** Normalize architect technique suggestion for display / provision payloads. */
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

export function applyWorldDraftToSimulation(currentSim, draft) {
    if (!draft) return currentSim;
    const sm = draft.system_math || {};
    const term = draft.terminology || {};
    return {
        ...currentSim,
        systemDirective: draft.system_directive || currentSim.systemDirective,
        narratorStyle: draft.narrator_style || currentSim.narratorStyle,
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
