import { describe, expect, it, vi } from 'vitest';
import {
    deleteStudioCharacter,
    linkCharacter,
    saveCharacterRecord,
    saveStandaloneAndLink,
} from './characterRecords.js';

function jsonResponse(body, status = 200) {
    return {
        ok: status >= 200 && status < 300,
        status,
        text: async () => (typeof body === 'string' ? body : JSON.stringify(body)),
    };
}

describe('characterRecords', () => {
    it('saves a record and returns the server text on failure', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(jsonResponse({ ok: true }))
            .mockResolvedValueOnce(jsonResponse('name required', 400));
        vi.stubGlobal('fetch', fetchMock);

        const saved = await saveCharacterRecord({
            apiBase: 'http://localhost:8000/',
            worldId: 'ashfall',
            charKey: 'kim',
            character: { name: 'Ren' },
        });
        expect(saved).toEqual({ ok: true });
        expect(fetchMock.mock.calls[0][0]).toBe('http://localhost:8000/api/studio/character/save');
        expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
            world_id: 'ashfall',
            char_key: 'kim',
            character: { name: 'Ren' },
            is_override: false,
        });

        const failed = await saveCharacterRecord({
            apiBase: 'http://localhost:8000',
            worldId: 'standalone',
            charKey: 'kim',
            character: {},
        });
        expect(failed).toEqual({ ok: false, errorText: 'name required' });
        vi.unstubAllGlobals();
    });

    it('links a library key into a world', async () => {
        const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
        vi.stubGlobal('fetch', fetchMock);
        const linked = await linkCharacter({
            apiBase: 'http://localhost:8000',
            worldId: 'ashfall',
            charKey: 'kim',
        });
        expect(linked.ok).toBe(true);
        expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
            world_id: 'ashfall',
            char_key: 'kim',
        });
        vi.unstubAllGlobals();
    });

    it('stops the link when the library save fails', async () => {
        const fetchMock = vi.fn().mockResolvedValue(jsonResponse('nope', 500));
        vi.stubGlobal('fetch', fetchMock);
        const result = await saveStandaloneAndLink({
            apiBase: 'http://localhost:8000',
            worldId: 'ashfall',
            charKey: 'kim',
            character: { name: 'Ren' },
        });
        expect(result).toEqual({ ok: false, errorText: 'nope' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(JSON.parse(fetchMock.mock.calls[0][1].body).world_id).toBe('standalone');
        vi.unstubAllGlobals();
    });

    it('asks purge versus decouple and treats dismiss as decouple', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(jsonResponse({
                status: 'needs_resolve',
                links: [{ world_id: 'ashfall' }],
            }))
            .mockResolvedValueOnce(jsonResponse({ status: 'deleted' }));
        vi.stubGlobal('fetch', fetchMock);
        const confirm = vi.fn()
            .mockResolvedValueOnce(true)
            .mockResolvedValueOnce(false);
        const result = await deleteStudioCharacter({
            apiBase: 'http://localhost:8000',
            worldId: 'standalone',
            charKey: 'kim',
            label: 'Ren',
            confirm,
        });
        expect(result).toEqual({ ok: true, isLibrary: true });
        expect(confirm).toHaveBeenCalledTimes(2);
        expect(JSON.parse(fetchMock.mock.calls[1][1].body).resolve).toBe('decouple');
        vi.unstubAllGlobals();
    });

    it('does not post when the first confirm is dismissed', async () => {
        const fetchMock = vi.fn();
        vi.stubGlobal('fetch', fetchMock);
        const result = await deleteStudioCharacter({
            apiBase: 'http://localhost:8000',
            worldId: 'ashfall',
            charKey: 'kim',
            label: 'Ren',
            confirm: async () => false,
        });
        expect(result.cancelled).toBe(true);
        expect(result.isLibrary).toBe(false);
        expect(fetchMock).not.toHaveBeenCalled();
        vi.unstubAllGlobals();
    });
});
