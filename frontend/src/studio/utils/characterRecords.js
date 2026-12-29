function apiRoot(apiBase) {
    return String(apiBase || '').replace(/\/$/, '');
}

async function responseErrorText(res) {
    try {
        return await res.text();
    } catch {
        return '';
    }
}

/**
 * `create: true` is for a new card: the server never writes over an existing one, it takes
 * the next free key and returns it as `charKey`. Without it the named card is updated.
 */
export async function saveCharacterRecord({ apiBase, worldId, charKey, character, create = false }) {
    const res = await fetch(`${apiRoot(apiBase)}/api/studio/character/save`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            world_id: worldId,
            char_key: charKey,
            character,
            is_override: false,
            ...(create ? { create: true } : {}),
        }),
    });
    if (res.ok && create) {
        const data = await res.json().catch(() => ({}));
        return { ok: true, charKey: String(data?.char_key || charKey) };
    }
    if (res.ok) return { ok: true };
    return { ok: false, errorText: await responseErrorText(res) };
}

export async function linkCharacter({ apiBase, worldId, charKey }) {
    const res = await fetch(`${apiRoot(apiBase)}/api/studio/character/link`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ world_id: worldId, char_key: charKey }),
    });
    if (res.ok) return { ok: true };
    return { ok: false, errorText: await responseErrorText(res) };
}

/** Library save, then link that key into a world. Stops after the first failure. */
export async function saveStandaloneAndLink({ apiBase, worldId, charKey, character }) {
    const saved = await saveCharacterRecord({
        apiBase,
        worldId: 'standalone',
        charKey,
        character,
    });
    if (!saved.ok) return saved;
    return linkCharacter({ apiBase, worldId, charKey });
}

async function deleteRequest(apiBase, worldId, charKey, resolve) {
    const res = await fetch(`${apiRoot(apiBase)}/api/studio/character/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            world_id: worldId,
            char_key: charKey,
            ...(resolve ? { resolve } : {}),
        }),
    });
    const txt = await res.text();
    let data = {};
    try {
        data = JSON.parse(txt);
    } catch {
        data = { detail: txt };
    }
    return { res, data, txt };
}

/**
 * Confirm, delete, and if the library card is linked elsewhere ask purge vs decouple.
 * A dismiss on the second confirm means decouple, which is what the two screens already do.
 * Callers notify and refresh.
 */
export async function deleteStudioCharacter({ apiBase, worldId, charKey, label, confirm }) {
    const scopeWorld = worldId;
    const key = String(charKey || '').trim();
    const isLibrary = !scopeWorld || scopeWorld === 'standalone';
    const name = String(label || key).trim() || key;
    const ok = await confirm({
        title: isLibrary ? 'Delete character' : 'Remove from world',
        message: isLibrary
            ? `Delete "${name}" from the library?`
            : `Remove "${name}" from "${scopeWorld}"? Library copy stays.`,
        confirmText: isLibrary ? 'Delete' : 'Remove',
        type: 'danger',
    });
    if (!ok) return { ok: false, cancelled: true, isLibrary };

    let { res, data, txt } = await deleteRequest(apiBase, scopeWorld, key);
    if (data?.status === 'needs_resolve' && Array.isArray(data.links) && data.links.length) {
        const worlds = data.links.map((row) => row.world_id).filter(Boolean).join(', ');
        const purge = await confirm({
            title: 'Linked in other worlds',
            message: `"${name}" is linked in: ${worlds}. Purge those world copies, or decouple (freeze merged state locally)?`,
            confirmText: 'Purge world copies',
            cancelText: 'Decouple & delete library',
            type: 'danger',
        });
        ({ res, data, txt } = await deleteRequest(apiBase, scopeWorld, key, purge ? 'purge' : 'decouple'));
    }
    if (!res.ok) {
        return {
            ok: false,
            isLibrary,
            error: data?.detail || txt || `Delete failed (${res.status})`,
        };
    }
    return { ok: true, isLibrary };
}
