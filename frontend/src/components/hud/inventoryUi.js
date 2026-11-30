/** Shared inventory display helpers for HUD cards. */

import { joinMeta } from '../../utils/inlineText';
import { API_BASE } from '../../utils/apiBase';
import { resolveMediaUrl } from '../../utils/mediaUrl';

function humanizeSlug(raw) {
    const s = String(raw || '').trim();
    if (!s) return '';
    return s
        .replace(/[_-]+/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function looksLikeSlug(text) {
    const s = String(text || '').trim();
    return /^[a-z][a-z0-9_]*$/i.test(s) && (s.includes('_') || s === s.toLowerCase());
}

export function inventoryItemLabel(it) {
    const rawName = String(it?.name || it?.label || it?.title || '').trim();
    const id = String(it?.library_id || it?.id || '').trim();
    // Authored display names that already have casing stay as-is.
    if (rawName && rawName !== id && !looksLikeSlug(rawName) && /[A-Z]/.test(rawName)) {
        return rawName;
    }
    if (rawName && !looksLikeSlug(rawName) && /[A-Z]/.test(rawName)) {
        return rawName;
    }
    // Emergent / all-lowercase names and raw slugs get title case.
    return humanizeSlug(rawName || id) || '?';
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
        const raw = it[k];
        // Skip non-URL glyph/name values — real media paths only.
        if (typeof raw === 'string' && raw.trim() && !/[/\\.]/.test(raw) && !raw.includes(':')) {
            continue;
        }
        const resolved = resolveMediaUrl(raw, API_BASE);
        if (resolved) return resolved;
    }
    // Don't probe library icon URL when a glyph is set — avoids 404 flash.
    if (String(it.icon_name || '').trim()) return null;
    const id = String(it.library_id || it.id || '').trim();
    if (!id) return null;
    const slug = id.toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9_-]/g, '');
    if (!slug) return null;
    // Session cards are minted at play time and have no library file.
    if (slug.startsWith('session-')) return null;
    return resolveMediaUrl(`/api/library/items/${encodeURIComponent(slug)}/icon`, API_BASE);
}

export function normalizeInventoryList(character) {
    const raw = character?.state?.inventory ?? character?.inventory;
    return Array.isArray(raw) ? raw : [];
}

function normalizeHoverText(value) {
    return String(value || '').trim();
}

function slugish(text) {
    return normalizeHoverText(text).toLowerCase().replace(/[-_]/g, ' ');
}

/** Skip AI prompt blurbs / ids that only repeat the display name. */
function isRedundantBlurb(text, it) {
    const t = slugish(text);
    if (!t) return true;
    const name = slugish(inventoryItemLabel(it));
    const id = slugish(it?.id || it?.library_id || '');
    if (t === name || t === id) return true;
    if (name && (name.includes(t) || t.includes(name)) && t.length < name.length + 6) return true;
    return false;
}

/** Structured hover copy: display title + optional short description. */
export function inventoryItemHoverContent(it) {
    const name = inventoryItemLabel(it);
    const q = Number(it?.qty || 1);
    const title = q > 1 ? `${name} ×${q}` : name;

    const candidates = [it?.description, it?.effects, it?.notes, it?.prompt_blurb]
        .map(normalizeHoverText)
        .filter(Boolean);

    let description = '';
    for (const candidate of candidates) {
        if (isRedundantBlurb(candidate, it)) continue;
        description = candidate.length > 140 ? `${candidate.slice(0, 137)}…` : candidate;
        break;
    }

    return { title, description };
}

/** Flat string for aria labels and legacy callers. */
export function inventoryItemTooltip(it) {
    const { title, description } = inventoryItemHoverContent(it);
    return description ? joinMeta([title, description]) : title;
}
