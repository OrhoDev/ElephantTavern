// @vitest-environment happy-dom
import { act, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SessionProvider } from '../context/SessionProvider';
import { useChatState } from './useChatState';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const draft = (text) => ({ narration_text: text, panels: [], diagnostics: {} });
const twoDrafts = () => ([{
    turn: 1,
    user_input: 'hello',
    active_draft_index: 1,
    narration_text: 'second',
    drafts: [draft('first'), draft('second')],
}]);

describe('switching drafts', () => {
    let root;
    let host;
    let chat;
    let notify;
    let draftPosts;

    const keepLatest = (value) => { chat = value; };
    const noop = () => {};

    function Probe({ onRender }) {
        const value = useChatState({ onNotify: notify, input: '', setInput: noop });
        useEffect(() => { onRender(value); });
        return null;
    }

    beforeEach(async () => {
        notify = vi.fn();
        draftPosts = [];
        vi.stubGlobal('fetch', vi.fn(async (url, init) => {
            let body = {};
            if (init?.method === 'POST' && String(init.body || '').includes('draft_index')) {
                draftPosts.push(JSON.parse(init.body).draft_index);
                body = {
                    turn: 1,
                    turn_count: 1,
                    user_input: 'hello',
                    active_draft_index: 0,
                    pending_analyst: true,
                    diagnostics: { analyst_pipeline: { deferred: true, status: 'pending' } },
                };
            }
            return new Response(JSON.stringify(body), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            });
        }));
        host = document.createElement('div');
        root = createRoot(host);
        await act(async () => root.render(<SessionProvider><Probe onRender={keepLatest} /></SessionProvider>));
        await act(async () => chat.setTurns(twoDrafts()));
    });

    afterEach(async () => {
        await act(async () => root.unmount());
        vi.unstubAllGlobals();
    });

    it('keeps the chosen draft while its analyst is still running', async () => {
        await act(async () => { await chat.selectDraftAtTurn(0, 0); });
        expect(draftPosts).toEqual([0]);
        expect(notify).not.toHaveBeenCalled();
        expect(chat.turns[0].active_draft_index).toBe(0);
        expect(chat.analystPending).toBe(true);
    });

    it('still tells the engine when another state update is queued first', async () => {
        await act(async () => {
            chat.setTurns((prev) => [...prev]);
            await chat.selectDraftAtTurn(0, 0);
        });
        expect(draftPosts).toEqual([0]);
    });
});
