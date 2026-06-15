/** Shared inventory display helpers for HUD cards. */

import { joinMeta } from '../../utils/inlineText';

export function inventoryItemLabel(it) {
    return String(it?.name || it?.id || '?').trim() || '?';
}

export function inventoryItemInitial(it) {
    const label = inventoryItemLabel(it);
    const words = label.split(/\s+/).filter(Boolean);
    if (words.length >= 2) {
        return `${words[0][0] || ''}${words[1][0] || ''}`.toUpperCase();
    }
    return label.slice(0, 2).toUpperCase();
}

export function inventoryItemImageUrl(it) {
    if (!it || typeof it !== 'object') return null;
    const keys = ['image', 'img', 'icon', 'portrait', 'image_url', 'thumbnail', 'sprite', 'url'];
    for (const k of keys) {
        const v = it[k];
        if (typeof v === 'string' && /^https?:\/\//i.test(v.trim())) return v.trim();
    }
    return null;
}

export function normalizeInventoryList(character) {
    const raw = character?.state?.inventory ?? character?.inventory;
    return Array.isArray(raw) ? raw : [];
}

/** Full label for hover tooltips (quantity + optional notes). */
export function inventoryItemTooltip(it) {
    const label = inventoryItemLabel(it);
    const q = Number(it?.qty || 1);
    const parts = [q > 1 ? `${label} ×${q}` : label];
    const notes = typeof it?.notes === 'string' ? it.notes.trim() : '';
    if (notes) parts.push(notes);
    return joinMeta(parts);
}
