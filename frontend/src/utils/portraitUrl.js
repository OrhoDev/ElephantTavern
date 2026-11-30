const PLACEHOLDER_HOST_RE = /via\.placeholder\.com|placehold\.co/i;

/** Worlds with no cover file (204) — skip repeated img probes in Virtuoso rows. */
const _worldCoverAbsent = new Set();

export function markWorldCoverAbsent(worldId) {
    const w = String(worldId || '').trim().toLowerCase();
    if (w) _worldCoverAbsent.add(w);
}

export function clearWorldCoverAbsent(worldId) {
    const w = String(worldId || '').trim().toLowerCase();
    if (w) _worldCoverAbsent.delete(w);
}

export function isWorldCoverAbsent(worldId) {
    const w = String(worldId || '').trim().toLowerCase();
    return w ? _worldCoverAbsent.has(w) : false;
}

/** Chat HUD world cover URL (avatar size query param). */
export function buildWorldCoverChatUrl(apiBase, worldId) {
    const wid = String(worldId || '').trim();
    if (!wid || isWorldCoverAbsent(wid)) return '';
    const base = String(apiBase || '').replace(/\/$/, '');
    return withChatAvatarSize(
        `${base}/api/studio/world/cover?world_id=${encodeURIComponent(wid)}`,
    );
}

export function isBlockedPortraitUrl(raw) {
    return PLACEHOLDER_HOST_RE.test(String(raw || ''));
}

/** Prefer the server chat-avatar variant (~208px) for small HUD squares. */
export function withChatAvatarSize(url) {
    const s = String(url || '').trim();
    if (!s || s.startsWith('data:')) return s;
    try {
        const abs = /^https?:\/\//i.test(s) ? new URL(s) : new URL(s, 'http://local.invalid');
        const path = abs.pathname || '';
        if (!path.includes('/studio/portrait') && !path.includes('/studio/world/cover')) {
            return s;
        }
        abs.searchParams.set('size', 'avatar');
        if (/^https?:\/\//i.test(s)) return abs.toString();
        return `${abs.pathname}${abs.search}${abs.hash}`;
    } catch {
        const join = s.includes('?') ? '&' : '?';
        return `${s}${join}size=avatar`;
    }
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
