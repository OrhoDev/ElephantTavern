// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../../context/NotificationContext';
import ReplyCheck from './ReplyCheck';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => vi.unstubAllGlobals());

async function shown(answer, status = 200) {
    vi.stubGlobal('fetch', vi.fn(async (url) => (
        String(url).endsWith('/api/memory/check')
            ? new Response(JSON.stringify(answer), { status })
            : new Response(JSON.stringify({ notes: { 7: { text: 'Ren is an only child.', edited: false } }, scenes: {} }))
    )));
    const host = document.createElement('div');
    const root = createRoot(host);
    await act(async () => root.render(<NotificationProvider><ReplyCheck turnNo={9} /></NotificationProvider>));
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)); });
    const text = host.textContent;
    await act(async () => root.unmount());
    return text;
}

it('shows the words, the memory and a way to correct it', async () => {
    const text = await shown({ checked: 4, clashes: [{ note_id: 7, turn_number: 2, text: 'Ren is an only child.', said: 'My sister did.' }] });
    for (const part of ['My sister did.', 'Turn 2', 'Ren is an only child.', 'Correct', 'Forget']) expect(text).toContain(part);
});

it('tells a clean check, an empty memory and a failed check apart', async () => {
    expect(await shown({ checked: 4, clashes: [] })).toContain('Nothing here goes against the 4 remembered facts');
    expect(await shown({ checked: 0, clashes: [] })).toContain('no older memories');
    expect(await shown({ detail: 'The model gave no usable answer, so this reply was not checked. Try again.' }, 502)).toContain('was not checked');
});
