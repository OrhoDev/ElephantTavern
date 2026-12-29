// @vitest-environment happy-dom
import { act, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SessionProvider } from '../context/SessionProvider';
import { useChatState } from './useChatState';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
});
const savedTurn = () => ([{
    turn: 1,
    user_input: 'original message',
    active_draft_index: 0,
    narration_text: 'reply',
    drafts: [{ narration_text: 'reply', panels: [], diagnostics: {} }],
}]);
const untilAborted = (init) => new Promise((_, reject) => {
    init.signal.addEventListener('abort', () => reject(init.signal.reason));
});

let root;
let chat;
let notify;
let route;

function Probe({ onRender }) {
    const [input, setInput] = useState('');
    const value = useChatState({ onNotify: notify, input, setInput });
    useEffect(() => { onRender(value); });
    return null;
}
const keepLatest = (value) => { chat = value; };

async function mount() {
    root = createRoot(document.createElement('div'));
    await act(async () => root.render(<SessionProvider><Probe onRender={keepLatest} /></SessionProvider>));
}

beforeEach(async () => {
    sessionStorage.clear();
    notify = vi.fn();
    route = () => json({});
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        if (init?.signal?.aborted) throw init.signal.reason;
        return route(String(url), init);
    }));
    await mount();
});

afterEach(async () => {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
    vi.useRealTimers();
});

describe('typed text survives actions that do not send it', () => {
    beforeEach(async () => {
        await act(async () => { chat.setTurns(savedTurn()); chat.setInput('half-written'); });
    });

    it('rating a reply', async () => {
        route = () => new Response(`${JSON.stringify({ type: 'sync_complete', panels: [], turn: 1, turn_count: 1 })}\n`);
        await act(async () => { await chat.rateNarrationStyle({ sentiment: 'good', turn: 1 }); });
        expect(chat.input).toBe('half-written');
        expect(chat.styleFeedbackByTurn).toEqual({ 1: 'good' });
    });

    it('a rating that fails: thumb off, one toast, no error bubble', async () => {
        route = () => json({ detail: 'busy' }, 409);
        await act(async () => { await chat.rateNarrationStyle({ sentiment: 'good', turn: 1 }); });
        expect(chat.input).toBe('half-written');
        expect(chat.styleFeedbackByTurn).toEqual({});
        expect(chat.turns).toHaveLength(1);
        expect(notify).toHaveBeenCalledTimes(1);
    });

    it('regenerating', async () => {
        route = () => json({ type: 'sync_complete', turn: 1, turn_count: 1, narration_text: 'new' });
        await act(async () => { await chat.regenerateLatestTurn(); });
        expect(chat.input).toBe('half-written');
    });

    it('rewinding', async () => {
        route = () => json({ turn_log: savedTurn(), turn_count: 1 });
        await act(async () => { await chat.rewindToTurn(1, { confirm: async () => true }); });
        expect(chat.input).toBe('half-written');
    });
});

it('retrying a failed message does not leave a second copy in the composer', async () => {
    route = () => json({ detail: 'down' }, 500);
    await act(async () => { chat.setInput('hello'); });
    await act(async () => { await chat.submitTurn(null); });
    expect(chat.input).toBe('hello');
    route = () => json({ type: 'sync_complete', turn: 1, turn_count: 1, narration_text: 'hi' });
    await act(async () => { await chat.regenerateLatestTurn(); });
    expect(chat.input).toBe('');
});

describe('a failed edit of the last message', () => {
    beforeEach(async () => { await act(async () => { chat.setTurns(savedTurn()); }); });
    const regenerate = async () => {
        let result;
        await act(async () => { result = await chat.regenerateLatestTurn({ user_input: 'edited' }); });
        return result;
    };

    it('tells the editor it failed', async () => {
        route = () => json({ detail: 'All providers failed' }, 500);
        expect(await regenerate()).toBe(false);
        expect(chat.turns[0].user_input).toBe('original message');
        expect(chat.turns[0].providerError).toContain('All providers failed');
    });

    it('says why when the server is busy', async () => {
        route = () => json({ detail: 'World state is still saving' }, 409);
        expect(await regenerate()).toBe(false);
        expect(notify).toHaveBeenCalledWith('World state is still saving', 'error');
    });
});

describe('how long a reply may take', () => {
    const streamEvery = (ms) => (url, init) => {
        if (!url.endsWith('/api/turn')) return json({});
        const chunk = new TextEncoder().encode(`${JSON.stringify({ type: 'chunk', text: 'word ' })}\n`);
        let timer;
        return new Response(new ReadableStream({
            start(controller) {
                timer = setInterval(() => controller.enqueue(chunk), ms);
                init.signal.addEventListener('abort', () => {
                    clearInterval(timer);
                    controller.error(init.signal.reason);
                });
            },
        }));
    };
    const send = async () => {
        vi.useFakeTimers();
        await act(async () => { chat.setInput('hi'); });
        await act(async () => { void chat.submitTurn(null); });
    };
    const wait = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

    it('keeps going while words arrive, even past ten minutes', async () => {
        route = streamEvery(20000);
        await send();
        await wait(1200000);
        expect(chat.turns[0]._isStreaming).toBe(true);
        expect(chat.turns[0].isError).toBeFalsy();
        await act(async () => { chat.stopTurn(); });
    });

    it('waits nine minutes for a first word, then gives up on silence', async () => {
        route = streamEvery(3600000);
        await send();
        await wait(540000);
        expect(chat.turns[0]._pending).toBe(true);
        await wait(61000);
        expect(chat.turns[0].isError).toBe(true);
        expect(chat.turns[0].text).toMatch(/nothing for 10 minutes/);
        expect(chat.input).toBe('hi');
    });
});

describe('each chat keeps its own text', () => {
    const open = (sid) => act(async () => { await chat.loadSession(sid); });
    const loads = (log = []) => () => json({ status: 'loaded', turn_log: log });

    it('a draft stays with its chat', async () => {
        route = loads();
        await open('A');
        await act(async () => { chat.setInput('for A'); });
        await open('B');
        expect(chat.input).toBe('');
        await act(async () => { chat.setInput('for B'); });
        await open('A');
        expect(chat.input).toBe('for A');
        await open('B');
        expect(chat.input).toBe('for B');
    });

    it('switching during a reply gives the message back in its own chat', async () => {
        route = loads();
        await open('A');
        route = (url, init) => (url.endsWith('/api/turn') ? untilAborted(init) : loads()());
        await act(async () => { chat.setInput('my message'); });
        await act(async () => { void chat.submitTurn(null); });
        await open('B');
        expect(chat.input).toBe('');
        expect(chat.turns).toEqual([]);
        await open('A');
        expect(chat.input).toBe('my message');
    });

    it('going Home during a reply keeps the message for later', async () => {
        route = loads();
        await open('A');
        route = (url, init) => {
            if (url.endsWith('/api/turn')) return untilAborted(init);
            return url.endsWith('/api/park') ? json({ status: 'parked', session_id: 'A' }) : loads()();
        };
        await act(async () => { chat.setInput('my message'); });
        await act(async () => { void chat.submitTurn(null); });
        await act(async () => { await chat.parkPlaySession(); });
        expect(chat.sessionId).toBeNull();
        expect(chat.input).toBe('');
        await open('A');
        expect(chat.input).toBe('my message');
    });

    it('a refused switch leaves no stuck reply and returns the message', async () => {
        route = loads();
        await open('A');
        route = (url, init) => (url.endsWith('/api/turn') ? untilAborted(init) : json({ detail: 'busy' }, 409));
        await act(async () => { chat.setInput('my message'); });
        await act(async () => { void chat.submitTurn(null); });
        await open('B');
        expect(chat.sessionId).toBe('A');
        expect(chat.turns).toEqual([]);
        expect(chat.input).toBe('my message');
    });

    it('a refused switch during a regenerate shows the old reply again', async () => {
        route = loads(savedTurn());
        await open('A');
        route = (url, init) => (url.endsWith('/regenerate') ? untilAborted(init) : json({ detail: 'busy' }, 409));
        await act(async () => { void chat.regenerateLatestTurn(); });
        expect(chat.turns[0]._pending).toBe(true);
        await open('B');
        expect(chat.turns[0]._pending).toBeFalsy();
        expect(chat.turns[0].narration_text).toBe('reply');
    });

    const reloadDuringReply = async (logAfter) => {
        route = loads();
        await open('A');
        route = (url, init) => (url.endsWith('/api/turn') ? untilAborted(init) : loads(logAfter)());
        await act(async () => { chat.setInput('my message'); });
        await act(async () => { void chat.submitTurn(null); });
        // A reload runs no cleanup: keep what the tab had stored at that moment.
        const stored = { ...sessionStorage };
        await act(async () => root.unmount());
        sessionStorage.clear();
        for (const [key, value] of Object.entries(stored)) sessionStorage.setItem(key, value);
        await mount();
        await open('A');
    };

    it('a reload during a reply brings the message back', async () => {
        await reloadDuringReply([]);
        expect(chat.input).toBe('my message');
    });

    it('but not when the chat already holds that turn', async () => {
        await reloadDuringReply([{ ...savedTurn()[0], user_input: 'my message' }]);
        expect(chat.input).toBe('');
    });
});
