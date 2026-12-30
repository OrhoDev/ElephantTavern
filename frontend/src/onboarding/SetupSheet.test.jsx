/** @vitest-environment happy-dom */

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import SetupSheet from './SetupSheet';

function clickButton(label) {
    const button = [...document.querySelectorAll('button')].find((node) => node.textContent.includes(label));
    if (!button) throw new Error(`missing button ${label}`);
    button.click();
}

describe('SetupSheet', () => {
    let root;
    let host;

    afterEach(() => {
        act(() => {
            root?.unmount();
        });
        host?.remove();
        root = null;
        host = null;
        vi.unstubAllGlobals();
    });

    async function renderSheet(props) {
        host = document.createElement('div');
        document.body.appendChild(host);
        root = createRoot(host);
        await act(async () => {
            root.render(
                <SetupSheet
                    apiBase=""
                    open
                    persistDone={false}
                    onClose={() => {}}
                    onReady={() => {}}
                    onAction={() => {}}
                    talkCharacters={[]}
                    {...props}
                />,
            );
        });
    }

    it('keeps the key step when the parent passes new callbacks', async () => {
        await renderSheet();
        await act(async () => {
            clickButton('I have a key');
        });
        expect(document.body.textContent).toContain('Your key');

        await act(async () => {
            root.render(
                <SetupSheet
                    apiBase=""
                    open
                    persistDone={false}
                    onClose={() => {}}
                    onReady={() => {}}
                    onAction={() => {}}
                    talkCharacters={[]}
                />,
            );
        });

        expect(document.body.textContent).toContain('Your key');
        expect(document.body.textContent).not.toContain('Before you chat');
    });

    it('stays on Talk after Save + Test refreshes the parent', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true,
            json: async () => ({ ok: true, status: 'saved' }),
        })));
        await renderSheet();
        await act(async () => {
            clickButton('I have a key');
        });
        const input = document.querySelector('input[type="password"]');
        const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        await act(async () => {
            setValue.call(input, 'gsk_test-key');
            input.dispatchEvent(new Event('input', { bubbles: true }));
        });
        await act(async () => {
            clickButton('Save + Test');
        });
        expect(document.body.textContent).toContain('Talk');

        await act(async () => {
            root.render(
                <SetupSheet
                    apiBase=""
                    open
                    persistDone={false}
                    onClose={() => {}}
                    onReady={() => {}}
                    onAction={() => {}}
                    talkCharacters={[]}
                />,
            );
        });

        expect(document.body.textContent).toContain('Talk');
        expect(document.body.textContent).not.toContain('Before you chat');
    });

    it('asks for the service only when the key does not say it', async () => {
        await renderSheet();
        await act(async () => clickButton('I have a key'));
        const input = document.querySelector('input[type="password"]');
        const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        const paste = (value) => act(async () => {
            setValue.call(input, value);
            input.dispatchEvent(new Event('input', { bubbles: true }));
        });
        await paste('sk-or-v1-abc');
        expect(document.body.textContent).toContain('This is a key for OpenRouter.');
        await paste('sk-0123');
        expect(document.body.textContent).toContain('Which service is it for?');
        const save = [...document.querySelectorAll('button')].find((node) => node.textContent.includes('Save + Test'));
        expect(save.disabled).toBe(true);
    });

    it('goes on by itself once OpenRouter is connected', async () => {
        vi.useFakeTimers();
        let state = 'waiting';
        const onReady = vi.fn();
        const tab = { location: {}, close: vi.fn() };
        vi.stubGlobal('open', vi.fn(() => tab));
        vi.stubGlobal('fetch', vi.fn(async (_url, init) => ({
            ok: true, json: async () => (init?.method === 'POST' ? { url: 'https://openrouter.ai/auth?x' } : { state, error: '' }),
        })));
        await renderSheet({ onReady });
        await act(async () => clickButton('Connect OpenRouter'));
        expect(tab.location.href).toBe('https://openrouter.ai/auth?x');
        await act(async () => { await vi.advanceTimersByTimeAsync(1300); });
        expect(document.body.textContent).toContain('Waiting for OpenRouter');
        state = 'done';
        await act(async () => { await vi.advanceTimersByTimeAsync(1300); });
        expect(document.body.textContent).toContain('Your name, then a person');
        expect(onReady).toHaveBeenCalledTimes(1);
        vi.useRealTimers();
    });

    it('sets up a local model from one button', async () => {
        const calls = [];
        let models = [];
        vi.stubGlobal('fetch', vi.fn(async (url, init) => {
            const path = String(url).replace('/api/settings/local/', '');
            if (init?.method === 'POST') calls.push(path);
            if (path === 'pull' && init?.method === 'POST') models = ['good:7b'];
            const body = {
                discover: { servers: [{ id: 'o', label: 'Ollama', kind: 'ollama', models }], recommended: { label: 'Good 7B', tag: 'good:7b', size_gb: 4 } },
                start: { ok: true }, pull: { state: 'done', ok: true }, smoke: { prose_ok: true, schema_ok: true }, accept: { ok: true },
            }[path];
            return { ok: true, json: async () => body };
        }));
        await renderSheet();
        await act(async () => clickButton('On this computer'));
        await act(async () => clickButton('Set it up for me'));
        await act(async () => { await new Promise((r) => { setTimeout(r, 30); }); });
        expect(calls).toEqual(['start', 'pull', 'smoke', 'accept']);
        expect(document.body.textContent).toContain('Your name, then a person');
    });
});
