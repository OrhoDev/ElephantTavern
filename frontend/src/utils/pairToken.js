const STORAGE_KEY = 'ET_PAIR_TOKEN';
const COOKIE = 'et_pair';

export function isPrivateLanHost(host) {
    const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(String(host || ''));
    if (!m) return false;
    const a = Number(m[1]);
    const b = Number(m[2]);
    if (a === 10) return true;
    if (a === 192 && b === 168) return true;
    if (a === 172 && b >= 16 && b <= 31) return true;
    return false;
}

export function isLoopbackHost(host) {
    const h = String(host || '').toLowerCase();
    return h === 'localhost' || h === '127.0.0.1' || h === '::1';
}

/**
 * True when this browser runs on the same machine as the server. Only loopback
 * clients may read/write keys, model routing, budgets, or pairing
 * (`api/localhost_guard.py`), so host-only UI must not render elsewhere.
 */
export function isHostBrowser(loc = typeof window === 'undefined' ? null : window.location) {
    if (!loc) return true;
    return isLoopbackHost(loc.hostname);
}

export function pairingRequiredHere(loc = typeof window === 'undefined' ? null : window.location) {
    if (!loc) return false;
    return !isHostBrowser(loc);
}

export function readPairToken() {
    try {
        return String(localStorage.getItem(STORAGE_KEY) || '').trim();
    } catch {
        return '';
    }
}

export function writePairToken(token) {
    const value = String(token || '').trim();
    try {
        if (value) localStorage.setItem(STORAGE_KEY, value);
        else localStorage.removeItem(STORAGE_KEY);
    } catch {
        /* ignore quota */
    }
    if (typeof document === 'undefined') return;
    if (value) {
        const secure = typeof window !== 'undefined' && window.location.protocol === 'https:'
            ? '; Secure'
            : '';
        document.cookie = `${COOKIE}=${encodeURIComponent(value)}; Path=/; SameSite=Lax; Max-Age=${60 * 60 * 24 * 400}${secure}`;
    } else {
        document.cookie = `${COOKIE}=; Path=/; Max-Age=0`;
    }
}

export function clearPairToken() {
    writePairToken('');
}

export function pairCodeFromLocation(loc = window.location) {
    try {
        const q = new URLSearchParams(loc.search || '').get('pair');
        if (q) return String(q).trim().toUpperCase();
        const hash = String(loc.hash || '');
        const m = /pair=([A-Z0-9]+)/i.exec(hash);
        if (m) return m[1].toUpperCase();
    } catch {
        /* ignore */
    }
    return '';
}

export function stripPairFromUrl() {
    if (typeof window === 'undefined' || !window.history?.replaceState) return;
    const url = new URL(window.location.href);
    url.searchParams.delete('pair');
    if (url.hash.toLowerCase().includes('pair=')) url.hash = '';
    window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
}

function isApiUrl(url) {
    const s = String(url || '');
    if (s.startsWith('/api/') || s === '/api' || s.includes('/api/')) return true;
    return false;
}

export function apiFetch(input, init = {}) {
    return window.fetch(input, init);
}

export function installApiFetchGuard() {
    if (typeof window === 'undefined' || window.__etPairFetch) return;
    const orig = window.fetch.bind(window);
    window.__etPairFetch = orig;
    window.fetch = (input, init = {}) => {
        const url = typeof input === 'string' ? input : input && input.url ? input.url : '';
        if (!isApiUrl(url)) return orig(input, init);
        const token = readPairToken();
        if (!token) return orig(input, init);
        const headers = new Headers(
            (init && init.headers) || (typeof Request !== 'undefined' && input instanceof Request ? input.headers : undefined),
        );
        if (!headers.has('Authorization') && !headers.has('X-ET-Pair-Token')) {
            headers.set('Authorization', `Bearer ${token}`);
        }
        if (typeof Request !== 'undefined' && input instanceof Request) {
            return orig(new Request(input, { ...init, headers }));
        }
        return orig(input, { ...init, headers });
    };
}
