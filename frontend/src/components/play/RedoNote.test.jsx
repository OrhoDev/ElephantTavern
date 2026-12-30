// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import RedoNote from './RedoNote';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

it('sends the note once there is one, and Escape leaves without a redo', async () => {
    const onRedo = vi.fn();
    const onCancel = vi.fn();
    const host = document.body.appendChild(document.createElement('div'));
    const root = createRoot(host);
    await act(async () => root.render(<RedoNote onRedo={onRedo} onCancel={onCancel} />));
    const input = host.querySelector('input');
    const [redo] = host.querySelectorAll('button');
    expect(redo.disabled).toBe(true);

    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, '  colder  ');
        input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => host.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));
    expect(onRedo).toHaveBeenCalledWith('colder');

    await act(async () => input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })));
    expect(onCancel).toHaveBeenCalledTimes(1);
    await act(async () => root.unmount());
});
