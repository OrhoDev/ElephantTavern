const PLACEHOLDER_HOST_RE = /via\.placeholder\.com|placehold\.co/i;

export function isBlockedPortraitUrl(raw) {
    return PLACEHOLDER_HOST_RE.test(String(raw || ''));
}

/** Resolve a portrait field to a loadable URL, or '' for monogram fallback. */
export function resolvePortraitUrl(raw, apiBase, worldId) {
    const s = String(raw || '').trim();
    if (!s || isBlockedPortraitUrl(s)) return '';
    if (s.startsWith('data:')) return s;

    const base = String(apiBase || '').replace(/\/$/, '');
    const wid = String(worldId || '').trim();
    const allowWorld = wid && wid.toLowerCase() !== 'standalone';

    const injectWorldIfPortraitApi = (urlObj) => {
        if (!allowWorld) return urlObj.toString();
        const path = urlObj.pathname || '';
        if (!path.includes('/studio/portrait')) return urlObj.toString();
        if (urlObj.searchParams.get('world_id')) return urlObj.toString();
        urlObj.searchParams.set('world_id', wid);
        return urlObj.toString();
    };

    if (/^https?:\/\//i.test(s)) {
        try {
            return injectWorldIfPortraitApi(new URL(s));
        } catch {
            return s;
        }
    }

    if (s.startsWith('/')) {
        const combined = `${base}${s}`;
        try {
            return injectWorldIfPortraitApi(new URL(combined));
        } catch {
            return combined;
        }
    }

    const norm = s.replace(/\\/g, '/');
    const av = /^avatars\/([^/]+)\.(png|jpe?g|webp)$/i.exec(norm);
    if (av) {
        const cid = av[1];
        if (allowWorld) {
            return `${base}/api/studio/portrait?world_id=${encodeURIComponent(wid)}&char_id=${encodeURIComponent(cid)}`;
        }
        return `${base}/api/studio/portrait?char_id=${encodeURIComponent(cid)}`;
    }
    return s;
}
