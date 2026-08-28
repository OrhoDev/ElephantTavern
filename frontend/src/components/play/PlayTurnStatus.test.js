import { describe, expect, it } from 'vitest';
import { buildPlayTurnStatusLines, playRailHintsFromDiagnostics } from './PlayTurnStatus';

describe('playRailHintsFromDiagnostics', () => {
    it('highlights diagnostics when turn diagnostics exist', () => {
        expect(playRailHintsFromDiagnostics({ turn_rail: [], llm_routes: [] })).toEqual({
            diagnostics: true,
            cast: false,
        });
    });

    it('highlights cast when occupancy reports an arrival', () => {
        expect(playRailHintsFromDiagnostics({
            turn_rail: [{ id: 'occupancy', ran: true, reason: 'arrived', detail: 'Kim Pine' }],
        })).toEqual({
            diagnostics: true,
            cast: true,
        });
    });
});

describe('buildPlayTurnStatusLines', () => {
    it('includes narrator model when no fallback occurred', () => {
        const lines = buildPlayTurnStatusLines({
            llm_routes: [{ stage: 'narrator', provider: 'groq', model: 'llama-3.3-70b-versatile' }],
        });
        expect(lines).toEqual(['groq/llama-3.3-70b-versatile']);
    });

    it('prefers fallback summary over narrator model', () => {
        const lines = buildPlayTurnStatusLines({
            llm_routes: [
                { stage: 'narrator', provider: 'openai', model: 'gpt-4o', fallback_used: true },
                { stage: 'narrator', provider: 'groq', model: 'llama-3.3-70b-versatile', fallback_used: false },
            ],
        });
        expect(lines[0]).toMatch(/^Fell back:/);
    });
});
