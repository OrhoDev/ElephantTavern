// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../../context/NotificationContext';
import RememberedList from './RememberedList';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => vi.unstubAllGlobals());

const flush = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });

it('corrects and forgets what is still in this chat, and only shows the rest', async () => {
    const server = {
        notes: { 7: { text: 'Ren was born in Vell.', edited: false } },
        scenes: { 3: { forgotten: false } },
    };
    const sent = [];
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        if (init?.method === 'PUT') {
            const body = JSON.parse(init.body);
            sent.push([String(url).split('/api/memory/')[1], body]);
            if (String(url).includes('/notes/')) server.notes[7] = { text: body.text, edited: true };
            else server.scenes[3] = { forgotten: body.forgotten };
        }
        return new Response(JSON.stringify(server));
    }));
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => root.render(
        <NotificationProvider>
            <RememberedList
                facts={[{ note_id: 7, turn_number: 1, text: 'Ren was born in Vell.' }, { note_id: 8, turn_number: 2, text: 'From another chat.' }]}
                scenes={[{ id: 3, turn_number: 1, snippet: 'They talk by the carts.' }]}
            />
        </NotificationProvider>,
    ));
    await flush();
    const button = (label) => [...host.querySelectorAll('button')].find((b) => b.textContent === label);
    const press = async (label) => { await act(async () => button(label).click()); await flush(); };
    expect([...host.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Correct', 'Forget', 'Forget this scene']);

    await press('Correct');
    await act(async () => {
        const box = host.querySelector('textarea');
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, 'Ren was born in Orrin.');
        box.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await press('Save');
    expect(host.textContent).toContain('Ren was born in Orrin.');
    expect(host.textContent).toContain('Corrected by you');
    await press('Forget');
    expect(host.textContent).toContain('Forgotten');
    await press('Forget this scene');
    expect(button('Remember it again')).toBeTruthy();
    expect(sent).toEqual([
        ['notes/7', { text: 'Ren was born in Orrin.' }],
        ['notes/7', { text: '' }],
        ['scenes/3', { forgotten: true }],
    ]);
    await act(async () => root.unmount());
    host.remove();
});
