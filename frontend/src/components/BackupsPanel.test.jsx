// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../context/NotificationContext';
import BackupNotice from './BackupNotice';
import BackupsPanel from './BackupsPanel';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const good = { id: '2026-12-30_090000', kind: 'daily', at: '2026-12-30T09:00:00', stories: 12 };
const broken = { id: '2026-12-31_100000_before', kind: 'before_restore', at: '2026-12-31T10:00:00', stories: null };
const base = { enabled: true, problem: '', restore: null, restored: null, backups: [broken, good], folder: '/data/backups' };
let info;
let sent;
let root;
let host;

const flush = async () => {
    for (let i = 0; i < 4; i += 1) await act(async () => { await new Promise((done) => setTimeout(done, 2)); });
};
const buttons = (text) => [...host.querySelectorAll('button')].filter((b) => b.textContent.trim() === text);
const click = async (el) => { await act(async () => el.click()); await flush(); };
const show = async (node) => {
    await act(async () => root.render(<NotificationProvider>{node}</NotificationProvider>));
    await flush();
};

beforeEach(() => {
    info = base;
    sent = [];
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        if (init?.method) sent.push([init.method, String(url), init.body ? JSON.parse(init.body) : null]);
        if (String(url).endsWith('/restore')) info = { ...info, restore: { id: good.id, what: 'stories' } };
        return new Response(JSON.stringify(info));
    }));
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
});

afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
});

it('asks before it brings stories back, then says to reopen the app', async () => {
    await show(<BackupsPanel apiBase="" />);
    expect(host.textContent).toContain('12 stories');
    expect(buttons('Bring back stories')).toHaveLength(1); // The unreadable one offers nothing.
    await click(buttons('Bring back stories')[0]);
    expect(sent).toEqual([]);
    await click(buttons('Bring back')[0]);
    expect(sent).toEqual([['POST', '/api/backups/restore', { id: good.id, what: 'stories' }]]);
    expect(host.textContent).toContain('open it again');
});

it('Home stays quiet when all is well and speaks up when the stories are damaged', async () => {
    await show(<BackupNotice apiBase="" onOpen={() => {}} />);
    expect(host.querySelector('.et-home-banner')).toBeNull();
    info = { ...base, problem: 'damaged' };
    const open = vi.fn();
    await show(<BackupNotice key="again" apiBase="" onOpen={open} />);
    expect(host.textContent).toContain('damaged');
    await click(buttons('Open backups')[0]);
    expect(open).toHaveBeenCalled();
});
