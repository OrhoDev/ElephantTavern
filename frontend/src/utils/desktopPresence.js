/**
 * Keep the desktop engine alive while any page is open, and let it exit
 * after the last one closes. A refresh reuses the same tab id and checks
 * in again during the engine's short grace.
 */
import { API_BASE } from './apiBase';

const CLIENT_KEY = 'et_desktop_client';
const BEAT_MS = 10000;

function clientId() {
    try {
        let id = sessionStorage.getItem(CLIENT_KEY);
        if (!id) {
            id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
            sessionStorage.setItem(CLIENT_KEY, id);
        }
        return id;
    } catch {
        return 'tab';
    }
}

function presenceUrl(bye) {
    const params = new URLSearchParams({ client: clientId() });
    if (bye) params.set('bye', '1');
    return `${API_BASE}/api/desktop/presence?${params.toString()}`;
}

function beat(bye) {
    const url = presenceUrl(bye);
    if (bye && typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function') {
        navigator.sendBeacon(url);
        return;
    }
    fetch(url, { method: 'POST', keepalive: true }).catch(() => {});
}

export function installDesktopPresence() {
    if (typeof window === 'undefined') return;
    fetch(`${API_BASE}/api/ping`)
        .then((response) => (response.ok ? response.json() : null))
        .then((body) => {
            if (!body || body.desktop !== true) return undefined;
            beat(false);
            const timer = window.setInterval(() => beat(false), BEAT_MS);
            const leave = () => beat(true);
            window.addEventListener('pagehide', leave);
            return () => {
                window.clearInterval(timer);
                window.removeEventListener('pagehide', leave);
            };
        })
        .catch(() => {});
}
