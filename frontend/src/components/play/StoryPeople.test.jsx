// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { NotificationProvider } from '../../context/NotificationContext';
import StoryPeople from './StoryPeople';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => vi.unstubAllGlobals());

const flush = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });

it('lists people, keeps one, and stays away when there is nobody', async () => {
    const pike = { id: 4, name: 'Sacristan Pike', facts: { job: 'runs the freight' }, character_id: '' };
    let people = [pike];
    const sent = [];
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
        if (init?.method === 'POST') {
            sent.push(String(url).split('/api/session/people/')[1]);
            people = [{ ...pike, character_id: 'sacristan_pike' }];
            return new Response(JSON.stringify({ status: 'kept', name: pike.name }));
        }
        return new Response(JSON.stringify({ people }));
    }));
    const host = document.body.appendChild(document.createElement('div'));
    const root = createRoot(host);
    const show = (key) => act(async () => root.render(
        <NotificationProvider><StoryPeople refreshKey={key} /></NotificationProvider>,
    ));
    const button = (text) => [...host.querySelectorAll('button')].find((b) => b.textContent.includes(text));
    await show(1);
    await flush();
    await act(async () => button('Met in this story (1)').click());
    expect(host.textContent).toContain('job: runs the freight');

    await act(async () => button('Keep as a character').click());
    await flush();
    expect(sent).toEqual(['4/keep']);
    expect(host.textContent).toContain('Has a character card');
    expect(button('Keep as a character')).toBeUndefined();

    people = [];
    await show(2);
    await flush();
    expect(host.textContent).not.toContain('Met in this story');
    await act(async () => root.unmount());
});
