// @vitest-environment happy-dom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../context/NotificationContext';
import Studio from './Studio';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const mira = [{ world_id: 'standalone', char_id: 'mira', name: 'Mira' }];
const flush = async () => {
    for (let i = 0; i < 6; i += 1) {
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
    }
};
let root;
let host;
const field = (text) => [...host.querySelectorAll('textarea')].find((el) => el.value === text);
const click = async (el) => { await act(async () => el.click()); await flush(); };
const button = (text) => [...document.querySelectorAll('button,a')].find((el) => el.textContent.trim() === text);

function Shell() {
    const [target, setTarget] = useState({ type: 'character', worldId: 'standalone', charId: 'mira' });
    return (
        <NotificationProvider>
            <Studio apiBase="" openTarget={target} onClearOpenTarget={() => setTarget(null)} initialCharacters={mira} initialWorlds={['standalone']} />
        </NotificationProvider>
    );
}

/** True when the browser would show its own "leave site?" question. */
const browserAsks = () => {
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
};

beforeEach(async () => {
    vi.stubGlobal('fetch', vi.fn(async (url) => {
        const path = String(url);
        let body = {};
        if (path.includes('/studio/characters')) body = mira;
        else if (path.endsWith('/api/worlds')) body = { worlds: ['standalone'], entries: [] };
        else if (path.includes('/studio/character?')) {
            body = { character: { type: 'character', name: 'Mira', personality: 'old text' }, linked_worlds: [], link_mode: 'missing' };
        }
        return new Response(JSON.stringify(body));
    }));
    vi.stubGlobal('matchMedia', (query) => ({ matches: query.includes('max-width'), addEventListener() {}, removeEventListener() {} }));
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
    await act(async () => root.render(<Shell />));
    await flush();
    expect(browserAsks()).toBe(false);
    const box = field('old text');
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, 'EDITED');
        box.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await flush();
});

afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
});

it('the phone back link asks before it drops an edit', async () => {
    await click(button('All entries'));
    expect(document.body.textContent).toContain('Leave anyway?');
    await click(button('Cancel'));
    expect(field('EDITED')).toBeTruthy();
    await click(button('All entries'));
    await click(button('Leave'));
    expect(field('EDITED')).toBeFalsy();
});

it('the browser asks before a reload, but only while there are edits', async () => {
    expect(browserAsks()).toBe(true);
    await click(button('All entries'));
    await click(button('Leave'));
    expect(browserAsks()).toBe(false);
});
