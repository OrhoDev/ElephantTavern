/** Resolve absolute or site-relative media URLs for HUD tiles. */

export function resolveMediaUrl(raw, apiBase = '') {
    const s = String(raw || '').trim();
    if (!s) return null;
    if (/^https?:\/\//i.test(s) || s.startsWith('data:')) return s;
    const base = String(apiBase || '').replace(/\/$/, '');
    if (s.startsWith('/')) return base ? `${base}${s}` : s;
    return null;
}
