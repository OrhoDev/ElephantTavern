/** @vitest-environment happy-dom */

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import TrackModal from './TrackModal';

describe('TrackModal', () => {
    let root;
    let host;

    afterEach(() => {
        act(() => {
            root?.unmount();
        });
        host?.remove();
        root = null;
        host = null;
        vi.restoreAllMocks();
    });

    it('keeps the audio preview when the parent passes a new close callback', async () => {
        const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:track-preview');
        host = document.createElement('div');
        document.body.appendChild(host);
        root = createRoot(host);

        await act(async () => {
            root.render(<TrackModal apiBase="" existing={null} onClose={() => {}} onCreated={() => {}} />);
        });

        const input = document.querySelector('input[type="file"]');
        const file = new File(['x'], 'gate-theme.mp3', { type: 'audio/mpeg' });
        await act(async () => {
            Object.defineProperty(input, 'files', { configurable: true, value: [file] });
            input.dispatchEvent(new Event('change', { bubbles: true }));
        });
        revoke.mockClear();

        await act(async () => {
            root.render(<TrackModal apiBase="" existing={null} onClose={() => {}} onCreated={() => {}} />);
        });

        expect(revoke).not.toHaveBeenCalled();
        expect(document.body.textContent).toContain('gate-theme');
    });
});
