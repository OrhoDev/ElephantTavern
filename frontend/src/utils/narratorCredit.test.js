import { describe, expect, it } from 'vitest';
import { narratorCreditFromTurn } from './narratorCredit';

describe('narratorCreditFromTurn', () => {
    it('names the narrator that wrote the reply', () => {
        expect(narratorCreditFromTurn({
            diagnostics: {
                llm_routes: [
                    { stage: 'classifier', provider: 'groq', model: 'openai/gpt-oss-20b' },
                    { stage: 'narrator', provider: 'deepseek', model: 'deepseek-flash' },
                ],
            },
        })).toBe('DeepSeek · deepseek-flash');
    });

    it('marks a backup hop', () => {
        expect(narratorCreditFromTurn({
            diagnostics: {
                llm_routes: [
                    { stage: 'narrator', provider: 'openrouter', model: 'liquid/lfm-3-1.7b:free', fallback_used: true },
                ],
            },
        })).toBe('OpenRouter · liquid/lfm-3-1.7b:free · backup');
    });

    it('stays quiet when the turn has no narrator route', () => {
        expect(narratorCreditFromTurn({ diagnostics: { llm_routes: [] } })).toBe('');
        expect(narratorCreditFromTurn({})).toBe('');
    });
});
