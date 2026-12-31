// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import App from './App';
import { NotificationProvider } from './context/NotificationContext';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

it.each([[true, false], [false, true]])('a new browser: with a model set up (%s), Setup opens: %s', async (ready, opens) => {
    localStorage.clear();
    vi.stubGlobal('fetch', vi.fn(async (url) => {
        const path = String(url);
        let body = {};
        if (path.endsWith('/api/worlds')) body = { worlds: [], entries: [] };
        else if (path.endsWith('/api/sessions')) body = { sessions: [] };
        else if (path.endsWith('/api/health')) body = { has_any_backend: ready };
        else if (path.endsWith('/api/home/catalog')) body = { worlds: [], library_personas: [] };
        return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
    }));
    const host = document.body.appendChild(document.createElement('div'));
    const root = createRoot(host);
    await act(async () => root.render(<NotificationProvider><App /></NotificationProvider>));
    for (let i = 0; i < 40; i += 1) {
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
        if (opens && document.body.textContent.includes('Before you chat')) break;
    }
    expect(document.body.textContent.includes('Before you chat')).toBe(opens);
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
});
