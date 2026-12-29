// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../context/NotificationContext';
import ModelSettings from './ModelSettings';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const flush = async () => {
    for (let i = 0; i < 5; i += 1) {
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
    }
};
let root;
let host;
const button = (text) => [...host.querySelectorAll('button')].find((b) => b.textContent.trim() === text);
const click = async (el) => { await act(async () => el.click()); await flush(); };

beforeEach(async () => {
    sessionStorage.setItem('et-settings-tab', 'models');
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        if (init?.method === 'DELETE') return new Response(JSON.stringify({ detail: 'cannot write .env' }), { status: 500 });
        let body = {};
        if (path.endsWith('/api/settings/models')) {
            body = { narrator: { assignments: [{ provider: 'openrouter', model: 'a/b', max_tokens: 1, temperature: 0, or_model_route: [] }] } };
        } else if (path.endsWith('/api/keys')) {
            body = { OPENAI_API_KEY: { set: true, provider: 'openai', preview: 'sk..' } };
        }
        return new Response(JSON.stringify(body));
    }));
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
    await act(async () => root.render(<NotificationProvider><ModelSettings apiBase="" /></NotificationProvider>));
    await flush();
});

afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    sessionStorage.clear();
    vi.unstubAllGlobals();
});

it('lets a second backup model be typed after a comma', async () => {
    await click(host.querySelector('.et-ms-task-head'));
    const box = host.querySelector('.et-ms-or-alt-input');
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    for (const ch of 'x/one,y/two') {
        await act(async () => {
            set.call(box, box.value + ch);
            box.dispatchEvent(new Event('input', { bubbles: true }));
        });
    }
    expect(box.value).toBe('x/one,y/two');
    await act(async () => { box.dispatchEvent(new FocusEvent('focusout', { bubbles: true })); });
    expect(box.value).toBe('x/one, y/two');
});

it('says so when a key could not be cleared', async () => {
    await click(button('Clear'));
    await click(button('Yes'));
    const toasts = [...document.querySelectorAll('.et-toast__message')].map((el) => el.textContent);
    expect(toasts).toEqual(['cannot write .env']);
});
