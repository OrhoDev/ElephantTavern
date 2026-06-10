/** Match roster row to session player token (id / char_key / display name). */
export function characterMatchesUserToken(c, userToken) {
    const ut = String(userToken ?? '').trim().toLowerCase();
    if (!ut) return false;
    const cid = String(c?.character_id ?? c?.char_key ?? '')
        .trim()
        .toLowerCase();
    if (cid && cid === ut) return true;
    const name = String(c?.name ?? '')
        .trim()
        .toLowerCase();
    if (!name) return false;
    if (name === ut) return true;
    if (ut.includes(name) || name.includes(ut)) return true;
    return false;
}

/** True when this roster row is the human player (not an NPC). */
export function isPlayerCharacter(c, { userToken = '', personaId = '' } = {}) {
    if (!c || typeof c !== 'object') return false;
    if (c.is_player) return true;
    if (characterMatchesUserToken(c, userToken)) return true;
    const pid = String(personaId ?? '').trim().toLowerCase();
    if (pid && characterMatchesUserToken(c, pid)) return true;
    return false;
}

export function isPersonaCharacter(c) {
    return String(c?.type || '').toLowerCase() === 'persona';
}

/** Human-facing label for the player (full name), not the canonical id slug. */
export function resolveUserDisplayName(userToken, characters = [], userCharacterLabel = '') {
    const label = String(userCharacterLabel || '').trim();
    if (label) return label;
    const ut = String(userToken ?? '').trim().toLowerCase();
    if (!ut) return 'You';
    for (const c of characters || []) {
        if (!isPlayerCharacter(c, { userToken: ut })) continue;
        const name = String(c?.name || '').trim();
        if (name) return name;
    }
    if (!ut.includes(' ')) {
        return ut
            .replace(/_/g, ' ')
            .replace(/\b\w/g, (ch) => ch.toUpperCase());
    }
    return String(userToken || '').trim() || 'You';
}
