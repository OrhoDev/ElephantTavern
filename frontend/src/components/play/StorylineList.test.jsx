// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../../context/NotificationContext';
import StorylineList from './StorylineList';
import { buildTurnStateReceipt } from './turnProofCopy';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => vi.unstubAllGlobals());

const flush = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });

it('shows what can be noticed, hides the rest, and changes one', async () => {
    const convoy = { n: 1, id: 'convoy', title: 'The unpaid convoy', stage: 'Signs', status: 'running', changing: false, signs: 'Guards sit idle.' };
    const quiet = { n: 2, id: 'well', title: '', stage: 'Quiet', status: 'running', changing: false, signs: '' };
    const done = { n: 3, id: 'old', title: 'Old debt', stage: 'Over', status: 'over', changing: false, signs: 'It was paid.' };
    let data = { on: true, storylines: [convoy, quiet, done], waiting: ['The dry well'] };
    const sent = [];
    vi.stubGlobal('fetch', vi.fn(async (_url, init) => {
        if (init?.method !== 'POST') return new Response(JSON.stringify(data));
        sent.push(JSON.parse(init.body));
        const status = sent.at(-1).what === 'pause' ? 'paused' : 'running';
        data = { ...data, storylines: [{ ...convoy, status }, quiet, done], waiting: [] };
        return new Response(JSON.stringify({ said: 'done' }));
    }));
    const host = document.body.appendChild(document.createElement('div'));
    const root = createRoot(host);
    const show = (key) => act(async () => root.render(
        <NotificationProvider><StorylineList refreshKey={key} /></NotificationProvider>,
    ));
    const buttons = (text) => [...host.querySelectorAll('button')].filter((b) => b.textContent.trim() === text);
    await show(1);
    await flush();
    await act(async () => [...host.querySelectorAll('button')].find((b) => b.textContent.includes('Storylines (3)')).click());
    expect(host.textContent).toContain('Guards sit idle.');
    expect(host.textContent).toContain('Something still too quiet to notice');
    expect(buttons('End')).toHaveLength(2); // the one that is over has no controls
    await act(async () => buttons('Start')[0].click());
    await flush();
    await act(async () => buttons('Pause')[0].click());
    await flush();
    expect(sent).toEqual([{ what: 'start', words: 'The dry well' }, { what: 'pause', words: '1' }]);
    expect(host.textContent).toContain('Paused');
    expect(buttons('Resume')).toHaveLength(1);

    data = { on: false, storylines: [], waiting: [] };
    await show(2);
    await flush();
    expect(host.textContent).not.toContain('Storylines');
    await act(async () => root.unmount());
});

it('the turn receipt says how a scene changed one', () => {
    const lines = (row) => buildTurnStateReceipt({ analyst_pipeline: { extractions: [{ type: 'storyline', committed: true, ...row }] } }).map((r) => r.text);
    expect(lines({ effect: 'better', label: 'The unpaid convoy' })).toEqual(['The unpaid convoy: this helped.']);
    expect(lines({ effect: 'settled', label: 'The unpaid convoy', outcome: 'The Guild paid.' })).toEqual(['The Guild paid.']);
    expect(lines({ effect: 'worse', label: '' })).toEqual([]);
});
