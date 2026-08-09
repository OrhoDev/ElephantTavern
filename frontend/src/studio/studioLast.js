/** Persist last non-draft Studio selection so reopen isn't a blank editor. */

export const STUDIO_LAST_LS_KEY = 'et_studio_last_v1';

/**
 * @typedef {{
 *   section: 'characters'|'worlds'|'techniques'|'items'|'tracks',
 *   selectedKey?: string|null,
 *   charPick?: { worldId: string, charId: string|null, initialEditingWorld?: string|null, lockEditingContext?: boolean }|null,
 *   worldPick?: string|null,
 *   isNewChar?: boolean,
 *   defaultType?: string,
 *   characterScope?: string,
 * }} StudioLast
 */

/** @returns {StudioLast|null} */
export function loadStudioLast() {
    try {
        const raw = localStorage.getItem(STUDIO_LAST_LS_KEY);
        if (!raw) return null;
        const data = JSON.parse(raw);
        if (!data || typeof data !== 'object') return null;
        const section = String(data.section || '');
        if (!['characters', 'worlds', 'techniques', 'items', 'tracks'].includes(section)) {
            return null;
        }
        return data;
    } catch {
        return null;
    }
}

/** @param {StudioLast} payload */
export function saveStudioLast(payload) {
    try {
        if (!payload?.section) return;
        // Never persist unsaved "new" drafts.
        if (payload.selectedKey === 'new:char' || payload.selectedKey === 'new:persona' || payload.selectedKey === 'new:world') {
            return;
        }
        if (payload.isNewChar) return;
        localStorage.setItem(STUDIO_LAST_LS_KEY, JSON.stringify(payload));
    } catch {
        /* ignore */
    }
}
