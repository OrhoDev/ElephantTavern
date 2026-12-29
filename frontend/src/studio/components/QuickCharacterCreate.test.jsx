// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../../context/NotificationContext';
import QuickCharacterCreate from './QuickCharacterCreate';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => vi.unstubAllGlobals());

it('creates under the key the server picked, then keeps updating that card', async () => {
    const saves = [];
    const uploads = [];
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        if (String(url).endsWith('/portrait')) {
            uploads.push(init.body.get('char_id'));
            return new Response(JSON.stringify({ portrait_url: '/api/studio/portrait?char_id=x' }));
        }
        saves.push(JSON.parse(init.body));
        return new Response(JSON.stringify({ status: 'saved', char_key: 'mira_2' }));
    }));
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    const onSaved = vi.fn();
    await act(async () => root.render(
        <NotificationProvider><QuickCharacterCreate apiBase="" onSaved={onSaved} /></NotificationProvider>,
    ));
    const name = host.querySelector('input.et-studio-input');
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(name, 'Mira');
        name.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const file = host.querySelector('input[type="file"]');
    Object.defineProperty(file, 'files', { value: [new File(['x'], 'a.png')] });
    await act(async () => { file.dispatchEvent(new Event('change', { bubbles: true })); });
    const press = () => act(async () => {
        [...host.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Save').click();
    });
    await press();
    await press();

    expect(uploads).toHaveLength(1);
    expect(uploads[0]).not.toBe('mira');
    expect(saves.map((s) => [s.char_key, s.create])).toEqual([['mira', true], ['mira_2', undefined]]);
    expect(onSaved.mock.calls.map(([info]) => info.charId)).toEqual(['mira_2', 'mira_2']);
    await act(async () => root.unmount());
    host.remove();
});
