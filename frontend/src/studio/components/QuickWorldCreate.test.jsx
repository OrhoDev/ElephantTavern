// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import QuickWorldCreate from './QuickWorldCreate';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => vi.unstubAllGlobals());

it.each(['Город Пепла', '灰の街'])('saves a world called %s', async (name) => {
    const saves = [];
    vi.stubGlobal('fetch', vi.fn(async (_url, init) => {
        saves.push(JSON.parse(init.body));
        return new Response('{}');
    }));
    const host = document.createElement('div');
    document.body.appendChild(host);
    await act(async () => createRoot(host).render(<QuickWorldCreate apiBase="" />));
    const box = host.querySelector('input.et-studio-input');
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(box, name);
        box.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
        [...host.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Save').click();
    });
    expect(saves[0].world_slug).toMatch(/^world_[0-9a-f]{8}$/);
    expect(saves[0].display_name).toBe(name);
});
