/** @vitest-environment happy-dom */

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PromptLibraryFields from './PromptLibraryFields';

const notify = vi.fn();
vi.mock('../../context/NotificationContext', () => ({ useNotifications: () => ({ notify }) }));

const page = (over = {}) => ({
    sections: [
        { id: 'kernel', label: 'Kernel', group: 'Narrator', text: 'Tell the story.', shipped: 'Tell the story.', customized: false },
        { id: 'style', label: 'Style', group: 'Narrator', text: 'My style.', shipped: 'Their style.', customized: true, original_changed: true },
    ],
    knobs: [{ id: 'goals.on', group: 'World', label: 'Goals move', help: '', default: true, value: true, switch: true, customized: false }],
    set: '', sets: [{ id: '', name: 'Main' }], worlds: {}, ...over,
});

describe('PromptLibraryFields', () => {
    let root;
    let host;
    let posts;
    let failing;

    const button = (label) => [...document.querySelectorAll('button')].find((node) => node.textContent.trim().startsWith(label));
    const click = (label) => act(async () => { button(label).click(); });
    const area = () => document.querySelector('textarea');
    const type = (text) => act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(area(), text);
        area().dispatchEvent(new Event('input', { bubbles: true }));
    });

    beforeEach(async () => {
        posts = [];
        failing = false;
        notify.mockClear();
        vi.stubGlobal('fetch', vi.fn(async (url, init) => {
            if (String(url).endsWith('/api/worlds')) return { ok: true, json: async () => ({ worlds: ['ashfall'] }) };
            const body = init ? JSON.parse(init.body) : null;
            if (body) posts.push(body);
            if (body && failing) return { ok: false, json: async () => ({ error: 'Disk is full' }) };
            if (body?.action === 'create') return { ok: true, json: async () => page({ set: '1', sets: [{ id: '', name: 'Main' }, { id: '1', name: body.name }] }) };
            const next = page();
            if (body?.section) next.sections[0] = { ...next.sections[0], text: body.text, customized: true };
            return { ok: true, json: async () => next };
        }));
        host = document.createElement('div');
        document.body.appendChild(host);
        root = createRoot(host);
        await act(async () => { root.render(<PromptLibraryFields />); });
    });

    afterEach(() => {
        act(() => root.unmount());
        host.remove();
        vi.unstubAllGlobals();
    });

    it('saves an open edit before going to another prompt, and stays when that fails', async () => {
        await type('Tell it slowly.');
        failing = true;
        await click('Style');
        expect(area().value).toBe('Tell it slowly.');
        expect(notify).toHaveBeenCalledWith('Disk is full', 'error');
        failing = false;
        await click('Style');
        expect(posts.at(-1)).toEqual({ section: 'kernel', text: 'Tell it slowly.', set: '' });
        expect(area().value).toBe('My style.');
        await click('Kernel');
        expect(area().value).toBe('Tell it slowly.');
    });

    it('shows the original without letting it be edited', async () => {
        await click('Style');
        expect(document.body.textContent).toContain('An update changed the original');
        await click('Show original');
        expect([area().value, area().readOnly]).toEqual(['Their style.', true]);
        await click('Kernel');
        await click('Style');
        expect([area().value, area().readOnly]).toEqual(['My style.', false]);
        expect(posts).toEqual([]);
    });

    it('turns a switch, and makes a set', async () => {
        await click('World');
        await act(async () => { document.querySelector('input[type=checkbox]').click(); });
        expect(posts.at(-1)).toEqual({ knob: 'goals.on', value: false, set: '' });
        await click('New from this');
        const name = document.querySelector('input[aria-label="Name of the set"]');
        await act(async () => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(name, 'Slow burn');
            name.dispatchEvent(new Event('input', { bubbles: true }));
        });
        await act(async () => { name.form.requestSubmit(); });
        expect(posts.at(-1)).toEqual({ action: 'create', name: 'Slow burn', copy_of: '' });
        expect(document.body.textContent).toContain('Not used anywhere yet.');
    });

    it('asks twice before resetting everything', async () => {
        await click('Reset all');
        expect(posts).toEqual([]);
        await click('Click again');
        expect(posts).toEqual([{ action: 'clear', set: '' }]);
    });
});
