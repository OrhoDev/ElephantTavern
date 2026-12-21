/**
 * Pure helpers for play slash-command parameter autocomplete.
 */

import { inventoryItemLabel, normalizeInventoryList } from '../components/hud/inventoryUi';
export const STATUS_EFFECTS = [
    'stunned', 'burnout', 'paralyzed', 'unconscious', 'frozen',
    'incapacitated', 'bleeding', 'poisoned', 'burning',
];

export const LOCK_TARGETS = ['time', 'location'];
export const WEEKDAYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'];
export const PASS_PRESETS = ['30m', '1h', '8h', '1d'];
export const STAT_KEYS = ['energy'];
export const FEEDBACK_FLAGS = ['world', 'refresh'];

/**
 * Quote-aware tokenization of the text after the slash command.
 * @param {string} rest
 * @returns {string[]}
 */
export function tokenizeSlashRest(rest) {
    const s = String(rest || '');
    const tokens = [];
    let i = 0;
    while (i < s.length) {
        while (i < s.length && /\s/.test(s[i])) i += 1;
        if (i >= s.length) break;
        if (s[i] === '"') {
            i += 1;
            let buf = '';
            while (i < s.length && s[i] !== '"') {
                buf += s[i];
                i += 1;
            }
            if (i < s.length && s[i] === '"') i += 1;
            tokens.push(buf);
            continue;
        }
        let buf = '';
        while (i < s.length && !/\s/.test(s[i])) {
            buf += s[i];
            i += 1;
        }
        tokens.push(buf);
    }
    return tokens;
}

/**
 * @param {string} input
 * @returns {{ command: string, tokens: string[], editingIndex: number, filter: string, trailingSpace: boolean } | null}
 */
export function getSlashArgContext(input) {
    const raw = String(input || '');
    if (!raw.startsWith('/')) return null;
    // Still typing the command token (no args yet), including bare "/".
    if (!/\s/.test(raw)) {
        return {
            command: raw.toLowerCase(),
            tokens: [],
            editingIndex: -1,
            filter: '',
            trailingSpace: false,
        };
    }
    const m = raw.match(/^(\/\S+)([\s\S]*)$/);
    if (!m) return null;
    const command = m[1].toLowerCase();
    const rest = m[2] || '';
    const tokens = tokenizeSlashRest(rest);
    const trailingSpace = rest.length > 0 && /\s$/.test(rest);
    const editingIndex = trailingSpace ? tokens.length : Math.max(0, tokens.length - 1);
    const filter = trailingSpace ? '' : String(tokens[tokens.length - 1] || '');
    return { command, tokens, editingIndex, filter, trailingSpace };
}

/**
 * Replace the arg being edited; returns new full input (no trailing space unless requested).
 * @param {string} input
 * @param {number} editingIndex
 * @param {string} value
 * @param {{ trailSpace?: boolean }} [opts]
 */
export function replaceSlashArg(input, editingIndex, value, opts = {}) {
    const ctx = getSlashArgContext(input);
    if (!ctx || ctx.editingIndex < 0 && editingIndex < 0) {
        return `${String(input || '').replace(/\s+$/, '')} ${formatSlashToken(value)}${opts.trailSpace ? ' ' : ''}`;
    }
    const tokens = [...ctx.tokens];
    while (tokens.length < editingIndex) tokens.push('');
    tokens[editingIndex] = value;
    const body = tokens.map(formatSlashToken).join(' ');
    const base = `${ctx.command} ${body}`.replace(/\s+$/, '');
    return opts.trailSpace ? `${base} ` : base;
}

export function formatSlashToken(value) {
    const v = String(value ?? '');
    if (!v) return '""';
    if (/\s/.test(v) || v.includes('"')) return `"${v.replace(/"/g, '')}"`;
    return v;
}

/** Minecraft-style prefix match on value, label, or any whitespace-separated word. */
function filterSuggest(items, filter) {
    const f = String(filter || '').replace(/"/g, '').toLowerCase();
    if (!f) return items;
    return items.filter((it) => {
        const value = String(typeof it === 'string' ? it : it.value).toLowerCase();
        const label = String(typeof it === 'string' ? it : (it.label || it.value)).toLowerCase();
        if (value.startsWith(f) || label.startsWith(f)) return true;
        return label.split(/[\s—\-_/]+/).some((word) => word.startsWith(f));
    });
}

function asSuggest(value, { label, tag } = {}) {
    return { value: String(value), label: label || String(value), tag: tag || '' };
}

export function characterNames(characters = []) {
    return (characters || [])
        .map((c) => String(c?.name || '').trim())
        .filter(Boolean);
}

export function techniqueSuggestions(characters = [], userChar = '') {
    const names = new Set();
    const needle = String(userChar || '').trim().toLowerCase();
    for (const ch of characters || []) {
        if (needle) {
            const n = String(ch?.name || '').trim().toLowerCase();
            const id = String(ch?.id || ch?.character_id || '').trim().toLowerCase();
            if (n !== needle && id !== needle) continue;
        }
        for (const t of [...(ch?.base_techniques || []), ...(ch?.state?.unlocked_techniques || [])]) {
            const label = typeof t === 'string'
                ? t
                : String(t?.name || t?.id || t?.label || '').trim();
            if (label) names.add(label);
        }
        const cds = ch?.state?.cooldowns;
        if (cds && typeof cds === 'object') {
            for (const key of Object.keys(cds)) {
                if (key) names.add(key);
            }
        }
    }
    if (!names.size) {
        for (const ch of characters || []) {
            for (const t of [...(ch?.base_techniques || []), ...(ch?.state?.unlocked_techniques || [])]) {
                const label = typeof t === 'string'
                    ? t
                    : String(t?.name || t?.id || t?.label || '').trim();
                if (label) names.add(label);
            }
            const cds = ch?.state?.cooldowns;
            if (cds && typeof cds === 'object') {
                for (const key of Object.keys(cds)) {
                    if (key) names.add(key);
                }
            }
        }
    }
    return [...names].sort((a, b) => a.localeCompare(b)).map((v) => asSuggest(v, { tag: 'Technique' }));
}

export function inventorySuggestions(character) {
    return normalizeInventoryList(character).map((it) => {
        const label = inventoryItemLabel(it);
        const id = String(it?.library_id || it?.id || '').trim();
        const value = label || id;
        return asSuggest(value, { label: id && id !== value ? `${label} (${id})` : label, tag: 'Item' });
    });
}

export function globalInventorySuggestions(globalInventory = []) {
    return (globalInventory || []).map((it) => {
        const label = inventoryItemLabel(it);
        const id = String(it?.library_id || it?.id || '').trim();
        const value = label || id;
        return asSuggest(value, { label: id && id !== value ? `${label} (${id})` : label, tag: 'Item' });
    });
}

export function locationSuggestions(worldConfig = {}) {
    const locs = worldConfig?.locations;
    const out = [];
    if (Array.isArray(locs)) {
        for (const loc of locs) {
            const label = String(loc?.name || loc?.label || loc?.id || '').trim();
            if (label) out.push(asSuggest(label, { tag: 'Location' }));
        }
    } else if (locs && typeof locs === 'object') {
        for (const [id, loc] of Object.entries(locs)) {
            const label = String(loc?.name || loc?.label || id || '').trim();
            if (label) out.push(asSuggest(label, { tag: 'Location' }));
        }
    }
    return out;
}

function clipPreview(text, max = 42) {
    const t = String(text || '').replace(/\s+/g, ' ').trim();
    if (!t) return '';
    return t.length <= max ? t : `${t.slice(0, max - 1)}…`;
}

/**
 * Recent narrated turns for /good|/bad autocomplete.
 * @param {Array} turns
 * @param {number} [limit]
 */
export function turnFeedbackSuggestions(turns = [], limit = 24) {
    const rows = [];
    for (const t of turns || []) {
        const turnNo = Number(t?.turn ?? t?.turn_count);
        if (!Number.isFinite(turnNo)) continue;
        const nar = String(t?.narration_text || t?.text || '').trim();
        if (!nar) continue;
        const preview = clipPreview(nar) || clipPreview(t?.user_input) || `Turn ${turnNo}`;
        rows.push(asSuggest(String(turnNo), {
            label: `${turnNo} — ${preview}`,
            tag: 'Turn',
        }));
    }
    rows.sort((a, b) => Number(b.value) - Number(a.value));
    return rows.slice(0, limit);
}

function findCharacterByName(characters, name) {
    const needle = String(name || '').replace(/"/g, '').trim().toLowerCase();
    if (!needle) return null;
    return (characters || []).find((c) => String(c?.name || '').trim().toLowerCase() === needle) || null;
}

function spawnNamePool(roster = [], worldConfig = {}) {
    const names = [];
    const seen = new Set();
    const push = (raw) => {
        const nm = String(raw || '').trim();
        if (!nm) return;
        const key = nm.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);
        names.push(nm);
    };
    for (const n of roster || []) push(n);
    const cfgChars = worldConfig?.characters;
    if (Array.isArray(cfgChars)) {
        for (const c of cfgChars) push(c?.name || c?.id || c);
    } else if (cfgChars && typeof cfgChars === 'object') {
        for (const [id, c] of Object.entries(cfgChars)) {
            push(c?.name || id);
        }
    }
    return names;
}

/**
 * Build parameter suggestions for the current slash input.
 * @returns {{ suggestions: Array<{value:string,label:string,tag:string}>, trailSpaceAfter?: boolean }}
 */
export function buildParameterSuggestions(input, {
    roster = [],
    characters = [],
    globalInventory = [],
    turns = [],
    worldConfig = {},
    userChar = '',
} = {}) {
    const ctx = getSlashArgContext(input);
    if (!ctx || ctx.editingIndex < 0) {
        return { suggestions: [] };
    }
    const { command, tokens, editingIndex, filter } = ctx;
    const charSuggest = () => characterNames(characters).map((n) => asSuggest(n, { tag: 'Target' }));
    const inScene = new Set(
        (characters || []).map((c) => String(c?.name || '').trim().toLowerCase()).filter(Boolean),
    );

    if (command === '/spawn') {
        // Suggest every world roster match (Minecraft-style). Tag ones already present
        // instead of hiding them — otherwise /spawn K looks "broken" when Ren is on stage.
        const available = spawnNamePool(roster, worldConfig).map((n) => {
            const present = inScene.has(String(n).toLowerCase());
            return asSuggest(n, { tag: present ? 'In scene' : 'Character' });
        });
        return {
            suggestions: filterSuggest(available, filter),
        };
    }

    if (['/damage', '/heal'].includes(command)) {
        if (editingIndex === 0) return { suggestions: [] }; // amount
        return { suggestions: filterSuggest(charSuggest(), filter) };
    }

    if (['/remove', '/dead', '/inv'].includes(command)) {
        return { suggestions: filterSuggest(charSuggest(), filter) };
    }

    if (command === '/condition') {
        if (editingIndex === 0) {
            return {
                suggestions: filterSuggest(
                    STATUS_EFFECTS.map((e) => asSuggest(e, { tag: 'Status effect' })),
                    filter,
                ),
                trailSpaceAfter: true,
            };
        }
        if (editingIndex === 1) return { suggestions: [] }; // duration
        if (editingIndex >= 2) {
            return { suggestions: filterSuggest(charSuggest(), filter) };
        }
    }

    if (command === '/stat') {
        if (editingIndex === 0) {
            return {
                suggestions: filterSuggest(
                    STAT_KEYS.map((k) => asSuggest(k, { tag: 'Stat' })),
                    filter,
                ),
                trailSpaceAfter: true,
            };
        }
        if (editingIndex === 1) return { suggestions: [] }; // delta
        if (editingIndex >= 2) {
            return { suggestions: filterSuggest(charSuggest(), filter) };
        }
    }

    if (command === '/give' || command === '/take') {
        if (editingIndex === 0) {
            return {
                suggestions: filterSuggest(charSuggest(), filter),
                trailSpaceAfter: true,
            };
        }
        if (editingIndex >= 1) {
            const ch = findCharacterByName(characters, tokens[0]);
            const items = command === '/take'
                ? inventorySuggestions(ch)
                : [
                    ...inventorySuggestions(ch),
                    ...globalInventorySuggestions(globalInventory),
                ];
            // de-dupe by value
            const seen = new Set();
            const uniq = [];
            for (const it of items) {
                const key = it.value.toLowerCase();
                if (seen.has(key)) continue;
                seen.add(key);
                uniq.push(it);
            }
            return { suggestions: filterSuggest(uniq, filter) };
        }
    }

    if (command === '/gadd' || command === '/guse') {
        return { suggestions: filterSuggest(globalInventorySuggestions(globalInventory), filter) };
    }

    if (command === '/use') {
        return { suggestions: filterSuggest(techniqueSuggestions(characters, userChar), filter) };
    }

    if (command === '/lock' || command === '/unlock') {
        return {
            suggestions: filterSuggest(
                LOCK_TARGETS.map((t) => asSuggest(t, { tag: 'Pin' })),
                filter,
            ),
        };
    }

    if (command === '/weekday') {
        return {
            suggestions: filterSuggest(
                WEEKDAYS.map((d) => asSuggest(d, { tag: 'Weekday' })),
                filter,
            ),
        };
    }

    if (command === '/pass') {
        return {
            suggestions: filterSuggest(
                PASS_PRESETS.map((p) => asSuggest(p, { tag: 'Duration' })),
                filter,
            ),
        };
    }

    if (command === '/location' || command === '/scene' || command === '/loc') {
        return { suggestions: filterSuggest(locationSuggestions(worldConfig), filter) };
    }

    if (command === '/place') {
        if (editingIndex === 0) {
            return {
                suggestions: filterSuggest(charSuggest(), filter),
                trailSpaceAfter: true,
            };
        }
        return { suggestions: filterSuggest(locationSuggestions(worldConfig), filter) };
    }

    if (command === '/rel') {
        if (editingIndex === 0 || editingIndex === 1) {
            return {
                suggestions: filterSuggest(charSuggest(), filter),
                trailSpaceAfter: true,
            };
        }
        return { suggestions: [] };
    }

    if (command === '/combat') {
        return {
            suggestions: filterSuggest(
                ['on', 'off'].map((v) => asSuggest(v, { tag: 'Combat' })),
                filter,
            ),
        };
    }

    if (command === '/good' || command === '/bad') {
        const hasWorld = tokens.some((t, i) => i < editingIndex && t.toLowerCase() === 'world')
            || (editingIndex > 0 && tokens[0]?.toLowerCase() === 'world');
        const hasRefresh = tokens.some((t, i) => i !== editingIndex && t.toLowerCase() === 'refresh');
        const hasTurn = tokens.some((t, i) => {
            if (i === editingIndex) return false;
            return /^@?\d+$/.test(t);
        });
        const out = [];
        if (!hasWorld && editingIndex === 0) {
            out.push(asSuggest('world', { tag: 'Scope' }));
        }
        if (!hasRefresh) {
            out.push(asSuggest('refresh', { tag: 'Flag' }));
        }
        if (!hasTurn) {
            out.push(...turnFeedbackSuggestions(turns));
        }
        // When typing a note after turn/flags, hide turn list if filter looks like prose
        const f = String(filter || '').replace(/"/g, '');
        const looksNumeric = !f || /^@?\d*$/.test(f);
        const filtered = filterSuggest(out, filter).filter((s) => {
            if (s.tag === 'Turn' && !looksNumeric && f && !/^\d/.test(f)) {
                // still allow if label matches
                return String(s.label).toLowerCase().includes(f.toLowerCase());
            }
            return true;
        });
        return { suggestions: filtered };
    }

    return { suggestions: [] };
}
