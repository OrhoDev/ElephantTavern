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
            clickButton('Use a key');
        });
        await act(async () => {
            clickButton('Another service');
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
            clickButton('Use a key');
        });
        await act(async () => {
            clickButton('Another service');
        });
        const input = document.querySelector('input[type="password"]');
        const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        await act(async () => {
            setValue.call(input, 'sk-test-key');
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
});
