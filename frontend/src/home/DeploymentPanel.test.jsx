// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../context/NotificationContext';
import DeploymentPanel from './DeploymentPanel';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const flush = async () => {
    for (let i = 0; i < 4; i += 1) {
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
    }
};
let root;
let host;
let saves;
let personas;
let onClose;
const button = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === text);
const click = async (el) => { await act(async () => el.click()); await flush(); };

async function open(onLaunchInit) {
    await act(async () => root.render(
        <NotificationProvider>
            <DeploymentPanel apiBase="" mode="world" world={{ id: 'w1', display_name: 'W1' }} catalog={{}} onClose={onClose} onLaunchInit={onLaunchInit} />
        </NotificationProvider>,
    ));
    await flush();
}

beforeEach(() => {
    localStorage.clear();
    saves = [];
    onClose = vi.fn();
    personas = [{ char_id: 'ana', name: 'Ana' }];
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        if (path.endsWith('/character/save')) {
            saves.push(JSON.parse(init.body));
            return new Response(JSON.stringify({ status: 'saved', char_key: 'persona_2' }));
        }
        return new Response(JSON.stringify(path.endsWith('/personas') ? personas : {}));
    }));
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
});

afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
});

it('stays open when the start fails and closes when it works', async () => {
    let finish;
    const onLaunchInit = vi.fn(() => new Promise((resolve) => { finish = resolve; }));
    await open(onLaunchInit);
    await click(button('Play now'));
    expect(button('Starting…').disabled).toBe(true);
    await act(async () => finish(false));
    expect(onClose).not.toHaveBeenCalled();
    await click(button('Play now'));
    await act(async () => finish(true));
    expect(onLaunchInit).toHaveBeenCalledTimes(2);
    expect(onClose).toHaveBeenCalledTimes(1);
});

it('a new persona never takes over an existing card', async () => {
    personas = [];
    await open(vi.fn());
    const box = host.querySelector('#et-deploy-inline-persona');
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(box, '美咲');
        box.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await click(button('Create persona'));
    expect(saves.map((s) => [s.char_key, s.create, s.character.name])).toEqual([['persona_33a89595', true, '美咲']]);
});
