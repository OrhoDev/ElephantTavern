/** Shared JSON paste helpers for Studio bulk import / link. */

export function entriesObjectFromJson(parsed) {
    if (Array.isArray(parsed)) {
        const out = {};
        for (const item of parsed) {
            if (!item || typeof item !== 'object' || Array.isArray(item)) continue;
            const id = String(item.id || item.name || '').trim();
            if (id) out[id] = item;
        }
        return out;
    }
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed;
    }
    throw new Error('Expected a JSON object or array of entries');
}

const ID_LIST_KEYS = ['ids', 'techniques', 'items', 'tracks', 'characters', 'char_keys', 'char_ids'];

export function idListFromJson(parsed, keys = ID_LIST_KEYS) {
    if (typeof parsed === 'string') {
        const s = parsed.trim();
        return s ? [s] : [];
    }
    if (Array.isArray(parsed)) {
        return parsed
            .map((x) => {
                if (typeof x === 'string' || typeof x === 'number') return String(x).trim();
                if (x && typeof x === 'object') {
                    return String(x.id || x.char_id || x.char_key || x.name || '').trim();
                }
                return '';
            })
            .filter(Boolean);
    }
    if (parsed && typeof parsed === 'object') {
        for (const k of keys) {
            if (Array.isArray(parsed[k])) {
                return idListFromJson(parsed[k], keys);
            }
        }
        const vals = Object.values(parsed);
        if (
            vals.length
            && vals.every((v) => typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean')
        ) {
            return Object.keys(parsed).map((k) => String(k).trim()).filter(Boolean);
        }
    }
    throw new Error('Expected a JSON array of ids or an object with an ids list');
}

export async function postLibraryImport(base, resource, entries, skipExisting = true) {
    const url = `${base.replace(/\/$/, '')}/api/library/${resource}/import`;
    const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ entries, skip_existing: skipExisting }),
    });
    if (!res.ok) {
        let detail = await res.text();
        try {
            const j = JSON.parse(detail);
            detail = typeof j.detail === 'string' ? j.detail : detail;
        } catch { /* */ }
        throw new Error(detail || `Import failed (${res.status})`);
    }
    return res.json();
}

export async function postCharactersImport(base, entries, { skipExisting = true, worldId = null, link = false } = {}) {
    const url = `${base.replace(/\/$/, '')}/api/studio/characters/import`;
    const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            entries,
            skip_existing: skipExisting,
            world_id: worldId || undefined,
            link_to_world: Boolean(link && worldId),
        }),
    });
    if (!res.ok) {
        let detail = await res.text();
        try {
            const j = JSON.parse(detail);
            detail = typeof j.detail === 'string' ? j.detail : detail;
        } catch { /* */ }
        throw new Error(detail || `Import failed (${res.status})`);
    }
    return res.json();
}

export async function postBulkLink(base, resource, worldId, ids) {
    const url = `${base.replace(/\/$/, '')}/api/studio/world/link-${resource}`;
    const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ world_id: worldId, ids }),
    });
    if (!res.ok) {
        let detail = await res.text();
        try {
            const j = JSON.parse(detail);
            detail = typeof j.detail === 'string' ? j.detail : detail;
        } catch { /* */ }
        throw new Error(detail || `Link failed (${res.status})`);
    }
    return res.json();
}

export function importSummary(data) {
    const imported = data?.imported?.length ?? data?.linked?.length ?? 0;
    const skipped = data?.skipped?.length ?? 0;
    const missing = data?.missing?.length ?? data?.missing_file?.length ?? 0;
    const errors = data?.errors?.length ?? 0;
    const parts = [];
    if (imported) parts.push(`${imported} added`);
    if (skipped) parts.push(`${skipped} skipped`);
    if (missing) parts.push(`${missing} missing`);
    if (errors) parts.push(`${errors} failed`);
    return parts.length ? parts.join(', ') : 'Nothing to import';
}
