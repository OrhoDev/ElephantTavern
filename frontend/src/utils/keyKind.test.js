import { describe, expect, it } from 'vitest';
import { keyKind } from './keyKind';

describe('keyKind', () => {
    it.each([
        ['  sk-or-v1-abc', 'openrouter'], ['sk-ant-api03-x', 'anthropic'], ['sk-proj-x', 'openai'], ['AIzaSyX', 'gemini'],
        ['gsk_x', 'groq'], ['csk-x', 'cerebras'], ['github_pat_x', 'github_models'],
        ['sk-0123456789abcdef', ''], ['hello', ''], ['', ''], [null, ''],
    ])('%s is %s', (value, provider) => expect(keyKind(value)).toBe(provider));
});
