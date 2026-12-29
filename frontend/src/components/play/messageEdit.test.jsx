// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../../context/NotificationContext';
import { PlayPreferencesProvider } from '../../context/PlayPreferencesProvider';
import PlayMessagePencil from './PlayMessagePencil';
import PlayTurnRow from './PlayTurnRow';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const turn = {
    turn: 1,
    user_input: 'original',
    active_draft_index: 0,
    narration_text: 'reply',
    drafts: [{ narration_text: 'reply', panels: [], diagnostics: {} }],
};
const setText = (el, value) => act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
});
const enter = (el, extra = {}) => act(async () => {
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, ...extra }));
});

const editors = {
    'chat bubble': (regenerate, shown) => (
        <PlayTurnRow
            turn={shown}
            idx={0}
            isLatestTurn
            loading={false}
            draftBusyTurnIdx={null}
            characters={[]}
            portraitMap={{}}
            latestUserPromptOverrideRef={{ current: null }}
            regenerateLatestTurn={regenerate}
            selectDraftAtTurn={() => {}}
        />
    ),
    'manga page': (regenerate, shown) => (
        <PlayMessagePencil
            role="user"
            enabled
            turn={shown}
            canonUserInput={shown.user_input}
            onRegenerateUser={regenerate}
        />
    ),
};

describe.each(Object.keys(editors))('editing the last message in the %s', (name) => {
    let root;
    let host;
    let regenerate;
    const render = (shown = turn) => act(async () => root.render(
        <NotificationProvider>
            <PlayPreferencesProvider>{editors[name](regenerate, shown)}</PlayPreferencesProvider>
        </NotificationProvider>,
    ));
    const box = () => host.querySelector('textarea');

    beforeEach(async () => {
        regenerate = vi.fn();
        vi.stubGlobal('fetch', vi.fn(async () => new Response('{}')));
        host = document.createElement('div');
        document.body.appendChild(host);
        root = createRoot(host);
        await render();
        await act(async () => host.querySelector('[aria-label="Edit your message"]').click());
        await setText(box(), 'edited wording');
    });

    afterEach(async () => {
        await act(async () => root.unmount());
        host.remove();
        vi.unstubAllGlobals();
    });

    it('reopens with the edit when the reply fails', async () => {
        regenerate.mockImplementation(async () => {
            await render({ ...turn, providerError: 'All providers failed' });
            return false;
        });
        await enter(box());
        expect(regenerate).toHaveBeenCalledWith({ user_input: 'edited wording' });
        expect(box()?.value).toBe('edited wording');
    });

    it('stays closed when the reply works', async () => {
        regenerate.mockResolvedValue(true);
        await enter(box());
        expect(box()).toBeNull();
    });

    it('does not send while an input method is composing', async () => {
        await enter(box(), { isComposing: true });
        expect(regenerate).not.toHaveBeenCalled();
        expect(box().value).toBe('edited wording');
    });
});
