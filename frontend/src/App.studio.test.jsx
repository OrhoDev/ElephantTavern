// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import App from './App';
import { NotificationProvider } from './context/NotificationContext';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const flush = async () => {
    for (let i = 0; i < 8; i += 1) {
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
    }
};
let root;
let host;
const button = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === text);
// The form has its own Cancel button, so take the one in the question.
const stay = () => [...document.querySelectorAll('.et-modal button')].find((b) => b.textContent.trim() === 'Cancel');
const click = async (el) => { await act(async () => el.click()); await flush(); };
const nameBox = () => [...host.querySelectorAll('input.et-studio-input')].find((el) => el.value === 'Half a world');

beforeEach(async () => {
    vi.stubGlobal('fetch', vi.fn(async (url) => {
        const path = String(url);
        let body = {};
        if (path.includes('/studio/characters')) body = [];
        else if (path.endsWith('/api/worlds')) body = { worlds: ['standalone'], entries: [] };
        else if (path.endsWith('/api/sessions')) body = { sessions: [] };
        else if (path.endsWith('/api/health')) body = { has_any_backend: true };
        else if (path.endsWith('/api/home/catalog')) {
            body = { worlds: [{ id: 'half_a_world' }], library_personas: [{ char_id: 'ana', name: 'Ana', is_default: true }] };
        } else if (path.endsWith('/api/init')) {
            return new Response(JSON.stringify({ detail: 'The world file is broken' }), { status: 500 });
        }
        return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
    }));
    window.history.replaceState(null, '', '/');
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
    await act(async () => root.render(<NotificationProvider><App /></NotificationProvider>));
    await flush();
    await click(button('Studio'));
    await click([...host.querySelectorAll('button')].find((b) => /worlds/i.test(b.textContent)));
    await click([...host.querySelectorAll('button')].find((b) => /new world/i.test(b.textContent + b.title + b.getAttribute('aria-label'))));
    const box = host.querySelector('input.et-studio-input');
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(box, 'Half a world');
        box.dispatchEvent(new Event('input', { bubbles: true }));
    });
});

afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
});

it('asks before the top bar drops unsaved Studio work', async () => {
    expect(nameBox()).toBeTruthy();
    await click(button('Settings'));
    expect(document.body.textContent).toContain('Leave anyway?');
    await click(stay());
    expect(nameBox()).toBeTruthy();
    await click(button('Settings'));
    await click(button('Leave'));
    expect(nameBox()).toBeFalsy();
});

it('asks before browser Back does', async () => {
    await act(async () => {
        window.history.replaceState(null, '', '/');
        window.dispatchEvent(new PopStateEvent('popstate', { state: null }));
    });
    await flush();
    expect(document.body.textContent).toContain('Leave anyway?');
    expect(nameBox()).toBeTruthy();
    await click(stay());
    expect(nameBox()).toBeTruthy();
    expect(window.location.pathname).toBe('/studio');
});

it('a start from Studio that fails says why', async () => {
    await click(button('Save'));
    await click(button('Deploy'));
    const toasts = [...document.querySelectorAll('.et-toast__message')].map((el) => el.textContent);
    expect(toasts).toContain('The world file is broken');
});
