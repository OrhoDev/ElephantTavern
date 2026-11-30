/** Shared filter/group helpers for Studio sidebar and library lists. */

function isPersona(c) {
    return String(c?.type || '').toLowerCase() === 'persona';
}

function personaLinkedToWorld(c, worldId) {
    if (!isPersona(c)) return false;
    const wid = String(worldId || '').toLowerCase();
    return (c.linked_worlds || []).some((w) => String(w).toLowerCase() === wid);
}

export function matchesStudioSearch(item, query, fields = ['name', 'id', 'char_id']) {
    const q = String(query || '').trim().toLowerCase();
    if (!q) return true;
    return fields.some((f) => String(item?.[f] || '').toLowerCase().includes(q));
}

export function filterStudioCharacters(characters, { scope = 'all', query = '' } = {}) {
    let list = [...(characters || [])];

    if (scope === 'personas') {
        list = list.filter((c) => isPersona(c));
    } else if (scope === 'unlinked') {
        list = list.filter((c) => {
            if (isPersona(c)) return false;
            return !(c.linked_worlds || []).length;
        });
    } else if (scope && scope !== 'all') {
        const wid = String(scope).toLowerCase();
        list = list.filter((c) => {
            if (isPersona(c)) return personaLinkedToWorld(c, wid);
            return (c.linked_worlds || []).some((w) => String(w).toLowerCase() === wid);
        });
    }

    const q = String(query || '').trim().toLowerCase();
    if (q) {
        list = list.filter((c) =>
            (c.name || '').toLowerCase().includes(q)
            || (c.char_id || '').toLowerCase().includes(q),
        );
    }

    return list.sort((a, b) => String(b.last_modified || '').localeCompare(String(a.last_modified || '')));
}

/** Resolve a world slug to its Studio/Home display label. */
export function worldDisplayName(worldId, worldEntries = null) {
    const id = String(worldId || '').trim();
    if (!id) return '';
    if (worldEntries && typeof worldEntries === 'object' && !Array.isArray(worldEntries)) {
        const hit = worldEntries[id] || worldEntries[id.toLowerCase()];
        const named = String(hit?.display_name || '').trim();
        if (named) return named;
    }
    if (Array.isArray(worldEntries)) {
        const hit = worldEntries.find((row) => String(row?.id || '').toLowerCase() === id.toLowerCase());
        const named = String(hit?.display_name || '').trim();
        if (named) return named;
    }
    return id;
}

export function groupStudioCharacters(characters, worlds, worldEntries = null) {
    const personas = [];
    const unlinked = [];
    const byWorld = new Map();

    for (const w of (worlds || []).filter((id) => id && id !== 'standalone')) {
        byWorld.set(String(w).toLowerCase(), []);
    }

    for (const c of characters || []) {
        if (isPersona(c)) {
            personas.push(c);
            const linked = (c.linked_worlds || []).map((w) => String(w).toLowerCase());
            for (const wid of linked) {
                if (!byWorld.has(wid)) byWorld.set(wid, []);
                const bucket = byWorld.get(wid);
                if (!bucket.some((x) => x.char_id === c.char_id)) bucket.push(c);
            }
            continue;
        }
        const linked = (c.linked_worlds || []).map((w) => String(w).toLowerCase());
        if (!linked.length) {
            unlinked.push(c);
            continue;
        }
        for (const wid of linked) {
            if (!byWorld.has(wid)) byWorld.set(wid, []);
            const bucket = byWorld.get(wid);
            if (!bucket.some((x) => x.char_id === c.char_id)) bucket.push(c);
        }
    }

    const sortByName = (a, b) => String(a.name || a.char_id || '').localeCompare(String(b.name || b.char_id || ''));
    personas.sort(sortByName);
    unlinked.sort(sortByName);
    for (const bucket of byWorld.values()) bucket.sort(sortByName);

    const groups = [];
    if (personas.length) {
        groups.push({ id: '__personas', label: 'Personas', items: personas });
    }
    for (const w of (worlds || []).filter((id) => id && id !== 'standalone')) {
        const key = String(w).toLowerCase();
        const items = byWorld.get(key) || [];
        if (items.length) {
            groups.push({ id: key, label: worldDisplayName(w, worldEntries), items });
        }
    }
    if (unlinked.length) {
        groups.push({ id: '__library', label: 'Library (unlinked)', items: unlinked });
    }
    return groups;
}

export function characterScopeOptions(characters, worlds, worldEntries = null) {
    const chars = characters || [];
    const countPersonas = chars.filter((c) => isPersona(c)).length;
    const countUnlinked = chars.filter((c) => {
        if (isPersona(c)) return false;
        return !(c.linked_worlds || []).length;
    }).length;

    const opts = [
        { value: 'all', label: `All (${chars.length})` },
        { value: 'personas', label: `Personas (${countPersonas})` },
        { value: 'unlinked', label: `Unlinked (${countUnlinked})` },
    ];

    for (const w of (worlds || []).filter((id) => id && id !== 'standalone')) {
        const key = String(w).toLowerCase();
        const count = chars.filter((c) => {
            if (isPersona(c)) return personaLinkedToWorld(c, key);
            return (c.linked_worlds || []).some((lw) => String(lw).toLowerCase() === key);
        }).length;
        opts.push({ value: w, label: `${worldDisplayName(w, worldEntries)} (${count})` });
    }
    return opts;
}

export function filterBySearch(items, query, fields = ['name', 'id']) {
    const q = String(query || '').trim().toLowerCase();
    if (!q) return items || [];
    return (items || []).filter((item) => matchesStudioSearch(item, q, fields));
}
