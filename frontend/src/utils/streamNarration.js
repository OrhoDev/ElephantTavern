/**
 * Extract visible narration prose from a partial streamed LLM response.
 * Hides <analysis>, beat plans, and other tags until <narration> content arrives.
 */
export function extractStreamingNarration(raw) {
    const s = String(raw || '');
    if (!s.trim()) return '';

    const open = s.match(/<\s*narration\b[^>]*>/i);
    if (!open) return '';

    let body = s.slice(open.index + open[0].length);
    const close = body.match(/<\s*\/\s*narration\s*>/i);
    if (close) {
        body = body.slice(0, close.index);
    }

    // Strip SYS_COMMAND echoes and beat plan prefixes the model sometimes emits inside narration.
    return body
        .replace(/\[SYS_COMMAND:\s*.*?\]/gi, '')
        .replace(/^BEAT\s*\d+:\s*/gim, '')
        .replace(/<\s*world_update\b[^>]*>[\s\S]*?(?:<\s*\/\s*world_update\s*>|$)/gi, '')
        .replace(/<\s*scene_update\b[^>]*>[\s\S]*?(?:<\s*\/\s*scene_update\s*>|$)/gi, '')
        .replace(/<\s*music_mood\b[^>]*>[\s\S]*?(?:<\s*\/\s*music_mood\s*>|$)/gi, '')
        .trim();
}

/** True when this session is a private one-on-one character DM (not world play). */
export function isCharacterDmSession(chatMode, worldName) {
    if (String(chatMode || '').toLowerCase() === 'character_dm') return true;
    const w = String(worldName || '').trim().toLowerCase();
    return w.startsWith('dm_');
}
