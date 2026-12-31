// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../context/NotificationContext';
import WorldEditor from './WorldEditor';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

/** A save is many requests in a row: done when no new one has been sent for a while. */
const flush = async () => {
    let sent = -1;
    for (let quiet = 0; quiet < 12; quiet += 1) {
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
        const now = globalThis.fetch.mock.calls.length;
        if (now !== sent) quiet = 0;
        sent = now;
    }
};

async function open() {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    const cast = [{ world_id: 'w1', char_id: 'mira', name: 'Mira' }];
    await act(async () => root.render(
        <NotificationProvider><WorldEditor apiBase="" worldId="w1" allCharacters={cast} notify={vi.fn()} /></NotificationProvider>,
    ));
    await flush();
    const click = async (el) => { await act(async () => el.click()); await flush(); };
    const buttons = (scope = host) => [...scope.querySelectorAll('button')];
    const save = async () => {
        await click(buttons().find((b) => /^Save/.test(b.textContent.trim())));
        const confirm = [...document.querySelectorAll('.et-modal button')].at(-1);
        if (confirm) await click(confirm);
    };
    const close = async () => { await act(async () => root.unmount()); host.remove(); };
    return { host, click, buttons, save, close };
}

afterEach(() => vi.unstubAllGlobals());

it('a suggested character gets its own card, once, even when the first save fails later on', async () => {
    const saves = [];
    const links = [];
    let linkOk = false;
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        const sent = init?.method === 'POST' ? JSON.parse(init.body) : null;
        if (path.endsWith('/analyst/world/stream')) {
            const result = { suggested_characters: [{ name: 'Mira', personality: 'new' }] };
            return new Response(`${JSON.stringify({ phase: 'done', result })}\n`);
        }
        if (path.endsWith('/character/save')) {
            saves.push([sent.char_key, sent.create]);
            return new Response(JSON.stringify({ status: 'saved', char_key: 'mira_2' }));
        }
        if (path.endsWith('/character/link')) {
            links.push(sent.char_key);
            return new Response('{}', { status: linkOk ? 200 : 500 });
        }
        const body = path.endsWith('/api/studio/world/w1')
            ? { config: { world_name: 'W1' }, world_rules: {}, characters: ['mira'] }
            : {};
        return new Response(JSON.stringify(body));
    }));
    const { host, click, buttons, save, close } = await open();
    const seed = host.querySelector('.et-studio-seed');
    await click(seed.querySelector('.et-studio-seed__toggle'));
    await act(async () => {
        const box = seed.querySelector('textarea');
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, 'a harbour town');
        box.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await click(buttons(seed).find((b) => /generate/i.test(b.textContent) && !b.classList.contains('et-studio-seed__toggle')));
    const stage = () => buttons().find((b) => /Stage character/.test(b.textContent + b.title + b.getAttribute('aria-label')));
    for (let i = 0; i < 40 && !stage(); i += 1) await flush(); // the answer comes in as a stream
    await click(stage());
    await save();
    linkOk = true;
    await save();
    expect(saves).toEqual([['mira', true], ['mira_2', undefined]]);
    expect(links).toEqual(['mira_2', 'mira_2']);
    await close();
});

it('sends the emptied list when the last character field is deleted', async () => {
    const schemas = [];
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        if (path.endsWith('/world/schema')) schemas.push(JSON.parse(init.body).character_schema);
        const body = path.endsWith('/api/studio/world/w1')
            ? { config: { world_name: 'W1', character_schema: [{ name: 'guild', type: 'text', values: [] }] }, world_rules: {}, characters: ['mira'] }
            : {};
        return new Response(JSON.stringify(body));
    }));
    const { host, click, buttons, save, close } = await open();
    for (const head of buttons().filter((b) => /Character schema/.test(b.textContent))) await click(head);
    await click(buttons(host.querySelector('.et-studio-schema-list')).at(-1));
    await save();
    expect(schemas).toEqual([[]]);
    await close();
});

it('keeps a faction as it was and saves a new one', async () => {
    const saved = [];
    const guild = { id: 'ash_guild', name: 'Ash Guild', description: 'Runs the tolls', goals: 'Every road', members: ['Mira', '{{user}}'], allies: [], enemies: ['Cinder Church'] };
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        if (path.endsWith('/world/factions')) saved.push(JSON.parse(init.body).factions);
        const body = path.endsWith('/api/studio/world/w1')
            ? { config: { world_name: 'W1' }, world_rules: {}, characters: ['mira'], factions: [guild] }
            : {};
        return new Response(JSON.stringify(body));
    }));
    const { click, buttons, save, close } = await open();
    await click(buttons().find((b) => /^Factions/.test(b.textContent.trim())));
    await click(buttons().find((b) => /Add faction/.test(b.textContent)));
    const names = [...document.querySelectorAll('input[placeholder="Ash Guild"]')];
    expect(names.map((n) => n.value)).toEqual(['Ash Guild', '']);
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(names[1], 'Free Companies');
        names[1].dispatchEvent(new Event('input', { bubbles: true }));
    });
    await save();
    expect(saved).toEqual([[guild, { name: 'Free Companies', description: '', goals: '', members: [], allies: [], enemies: [] }]]);
    await close();
});

it('keeps a storyline as it was and saves a new one', async () => {
    const saved = [];
    const convoy = {
        id: 'unpaid_convoy', title: 'The unpaid convoy', about: 'The Guild will not pay.',
        stages: [{ happens: 'The claim is put off, again.', signs: '' }, { happens: '', signs: 'Idle guards' }],
        endings: ['It pays, late.', 'The company leaves.'], starts: 3, days: null,
        who: ['Free Companies'], against: ['Ash Guild'], places: ['Gate'],
    };
    const byHand = { ...convoy, id: 'second', title: 'Second', starts: 'hand', days: 4 };
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        if (path.endsWith('/world/storylines')) saved.push(JSON.parse(init.body).storylines);
        const body = path.endsWith('/api/studio/world/w1')
            ? { config: { world_name: 'W1' }, world_rules: {}, characters: ['mira'], storylines: [convoy, byHand] }
            : {};
        return new Response(JSON.stringify(body));
    }));
    const { click, buttons, save, close } = await open();
    const type = (el, proto, text) => act(async () => {
        Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, text);
        el.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const labelled = (text) => [...document.querySelectorAll('label')].find((l) => l.textContent.startsWith(text));
    await click(buttons().find((b) => /^Storylines/.test(b.textContent.trim())));
    await click(buttons().find((b) => /Add storyline/.test(b.textContent)));
    await type([...document.querySelectorAll('input[placeholder="The unpaid convoy"]')].at(-1), HTMLInputElement, 'Dry well');
    await type(labelled('Signs: what people notice').querySelector('textarea'), HTMLTextAreaElement, 'Buckets come up muddy.');
    await save();
    expect(saved).toEqual([[convoy, byHand, {
        title: 'Dry well', about: '', stages: [{ happens: '', signs: '' }, { happens: '', signs: 'Buckets come up muddy.' }],
        endings: [], starts: 0, days: null, who: [], against: [], places: [],
    }]]);
    await close();
});

it('keeps the details of a place when the world is saved', async () => {
    const saved = [];
    const gate = {
        id: 'gate', name: 'Gate', parent: '', description: 'Toll booths', held_by: 'Ash Guild', house_rules: 'No blades',
        after_dark: 'Shut', leads_to: [{ to: 'Market', how: 'ramp: ten minutes' }, { to: 'Rim' }],
    };
    const plain = { id: 'market', name: 'Market', parent: '', description: '' };
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        const path = String(url);
        if (path.endsWith('/world/locations')) saved.push(JSON.parse(init.body).locations);
        const body = path.endsWith('/api/studio/world/w1')
            ? { config: { world_name: 'W1' }, world_rules: {}, characters: ['mira'], locations: [gate, plain] }
            : {};
        return new Response(JSON.stringify(body));
    }));
    const { save, close } = await open();
    await save();
    expect(saved).toEqual([[gate, plain]]);
    await close();
});
