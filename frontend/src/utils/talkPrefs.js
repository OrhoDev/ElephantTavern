const LS_TALK_PREFS = 'et_talk_prefs';

const BLOCKED_LABELS = new Set(['player', 'you']);

export function isValidPlayerLabel(name) {
    const s = String(name || '').trim();
    if (!s) return false;
    return !BLOCKED_LABELS.has(s.toLowerCase());
}

export function loadTalkPrefs() {
    try {
        const raw = JSON.parse(localStorage.getItem(LS_TALK_PREFS) || '{}');
        return raw && typeof raw === 'object' ? raw : {};
    } catch {
        return {};
    }
}

export function saveTalkPrefs(patch) {
    try {
        const prev = loadTalkPrefs();
        const next = { ...prev, ...(patch || {}), updatedAt: Date.now() };
        localStorage.setItem(LS_TALK_PREFS, JSON.stringify(next));
    } catch {
        /* ignore */
    }
}

export function persistTalkLaunch(overrides) {
    const personaId = String(overrides?.persona_id || '').trim().toLowerCase();
    const playerName = String(overrides?.user_character_label || '').trim();
    saveTalkPrefs({
        ...(personaId ? { personaId } : {}),
        ...(isValidPlayerLabel(playerName) ? { playerName } : {}),
    });
}
