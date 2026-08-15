/** Status-effect display helpers — mirror inventory tiles. */

import { API_BASE } from './apiBase';
import { resolveMediaUrl } from './mediaUrl';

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
    return /^[a-z][a-z0-9_-]*$/i.test(s) && (s.includes('_') || s.includes('-') || s === s.toLowerCase());
}

/** Normalize `state.status_effects` into a list of display rows. */
export function normalizeStatusEffects(statusEffects) {
    const raw = statusEffects && typeof statusEffects === 'object' ? statusEffects : {};
    const out = [];
    for (const [key, value] of Object.entries(raw)) {
        const id = String(key || '').trim();
        if (!id) continue;
        let turns = 0;
        let image = '';
        let iconName = '';
        let displayName = '';
        let description = '';
        if (value && typeof value === 'object' && !Array.isArray(value)) {
            turns = Number(value.turns ?? value.duration ?? value.remaining ?? 0) || 0;
            image = String(
                value.image || value.img || value.image_url || value.thumbnail || '',
            ).trim();
            // icon may be a glyph name (Flask) or legacy URL — only treat path-like as image.
            const iconRaw = String(value.icon || '').trim();
            if (!image && iconRaw && (/[/\\.]/.test(iconRaw) || iconRaw.includes(':'))) {
                image = iconRaw;
            }
            displayName = String(value.name || value.label || value.title || value.display_name || '').trim();
            description = String(value.description || value.notes || '').trim();
            iconName = String(value.icon_name || '').trim();
            if (!iconName && iconRaw && !image) iconName = iconRaw;
        } else {
            turns = Number(value) || 0;
        }
        const pretty = displayName || (looksLikeSlug(id) || /[_-]/.test(id) ? humanizeSlug(id) : id);
        out.push({
            id,
            name: pretty,
            qty: turns,
            turns,
            image,
            icon_name: iconName,
            description,
            kind: 'status',
        });
    }
    return out;
}

export function statusEffectLabel(it) {
    const rawName = String(it?.name || it?.label || it?.title || '').trim();
    const id = String(it?.id || '').trim();
    if (rawName && rawName !== id && !looksLikeSlug(rawName)) return rawName;
    if (rawName && !looksLikeSlug(rawName)) return rawName;
    return humanizeSlug(rawName || id) || '?';
}

export function statusEffectInitial(it) {
    const label = statusEffectLabel(it);
    const words = label.split(/\s+/).filter(Boolean);
    if (words.length >= 2) {
        return `${words[0][0] || ''}${words[1][0] || ''}`.toUpperCase();
    }
    return label.slice(0, 2).toUpperCase();
}

export function statusEffectImageUrl(it) {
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
    if (String(it.icon_name || '').trim()) return null;
    const id = String(it.id || it.name || '').trim();
    if (!id) return null;
    const slug = id.toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9_-]/g, '');
    if (!slug) return null;
    return resolveMediaUrl(`/api/library/status/${encodeURIComponent(slug)}/icon`, API_BASE);
}

export function statusEffectHoverContent(it) {
    const name = statusEffectLabel(it);
    const turns = Number(it?.turns ?? it?.qty ?? 0) || 0;
    const description = String(it?.description || '').trim();
    return {
        title: name,
        description: description
            ? (description.length > 140 ? `${description.slice(0, 137)}…` : description)
            : (turns > 0 ? `${turns} turn${turns === 1 ? '' : 's'} remaining` : ''),
    };
}

export function statusEffectTooltip(it) {
    const { title, description } = statusEffectHoverContent(it);
    return description ? `${title}. ${description}` : title;
}
