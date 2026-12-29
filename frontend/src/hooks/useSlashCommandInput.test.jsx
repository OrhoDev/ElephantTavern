// @vitest-environment happy-dom
import { act, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { useSlashCommandInput } from './useSlashCommandInput';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let slash;
const keepLatest = (value) => { slash = value; };
function Probe({ onRender }) {
    const value = useSlashCommandInput({ input: 'こんに', setInput() {} });
    useEffect(() => { onRender(value); });
    return null;
}

it('Enter sends only when no input method is composing', async () => {
    const root = createRoot(document.createElement('div'));
    await act(async () => root.render(<Probe onRender={keepLatest} />));
    const requestSubmit = vi.fn();
    const press = (extra) => act(async () => slash.handleInputKeyDown({
        key: 'Enter',
        preventDefault() {},
        currentTarget: { closest: () => ({ requestSubmit }) },
        ...extra,
    }, {}));
    await press({ nativeEvent: { isComposing: true } });
    await press({ keyCode: 229 });
    expect(requestSubmit).not.toHaveBeenCalled();
    await press({ nativeEvent: { isComposing: false }, keyCode: 13 });
    expect(requestSubmit).toHaveBeenCalledTimes(1);
    await act(async () => root.unmount());
});
