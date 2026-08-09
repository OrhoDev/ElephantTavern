const LS_SHOW_PORTRAITS = 'ET_CHAT_CARD_PORTRAITS';
const LS_OVERRIDES = 'ET_CHAT_CARD_PORTRAIT_OVERRIDES';

export function loadShowChatPortraits() {
    try {
        const v = localStorage.getItem(LS_SHOW_PORTRAITS);
        if (v === '0' || v === 'false') return false;
    } catch {
        /* ignore */
    }
    return true;
}

export function persistShowChatPortraits(show) {
    try {
        localStorage.setItem(LS_SHOW_PORTRAITS, show ? '1' : '0');
    } catch {
        /* ignore */
    }
}

function readOverrides() {
    try {
        const raw = JSON.parse(localStorage.getItem(LS_OVERRIDES) || '{}');
        return raw && typeof raw === 'object' ? raw : {};
    } catch {
        return {};
    }
}

function writeOverrides(map) {
    try {
        localStorage.setItem(LS_OVERRIDES, JSON.stringify(map));
    } catch {
        /* ignore */
    }
}

export function cardPortraitKey(sessionId, turnIdx, role) {
    return `${String(sessionId || 'local').trim()}:${Number(turnIdx)}:${role}`;
}

/** Narrator / omniscient world replies use role `world`; character replies use `ai`. */
export function aiCardPortraitRole(isOmniscientWorldPlay) {
    return isOmniscientWorldPlay ? 'world' : 'ai';
}

export function getCardPortraitOverride(key) {
    const map = readOverrides();
    const row = map[key];
    if (!row || typeof row !== 'object') return null;
    return {
        hidden: Boolean(row.hidden),
        customUrl: typeof row.customUrl === 'string' ? row.customUrl : '',
    };
}

export function setCardPortraitOverride(key, patch) {
    const map = readOverrides();
    const prev = map[key] || {};
    map[key] = { ...prev, ...patch };
    writeOverrides(map);
}

export function clearCardPortraitOverride(key) {
    const map = readOverrides();
    delete map[key];
    writeOverrides(map);
}

/** When session id arrives after optimistic `local` keys, keep portrait overrides. */
export function migrateCardPortraitScope(fromScope, toScope) {
    const from = String(fromScope || '').trim();
    const to = String(toScope || '').trim();
    if (!from || !to || from === to) return;
    const map = readOverrides();
    const prefix = `${from}:`;
    let changed = false;
    const next = { ...map };
    for (const [key, val] of Object.entries(map)) {
        if (!key.startsWith(prefix)) continue;
        const migrated = `${to}:${key.slice(prefix.length)}`;
        if (!next[migrated]) next[migrated] = val;
        delete next[key];
        changed = true;
    }
    if (changed) writeOverrides(next);
}
