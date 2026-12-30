import { describe, expect, it } from 'vitest';
import { isMechanicalSlashCommand } from './ooc';

describe('isMechanicalSlashCommand', () => {
    it.each(['/use Ember Step on the guard', '/roll I climb', '/ooc be brief', 'I climb'])('keeps the reply to %s on screen', (line) => {
        expect(isMechanicalSlashCommand(line)).toBe(false);
    });
    it.each(['/pass 8h', '/roll', '/use', '/used up'])('treats %s as a command', (line) => {
        expect(isMechanicalSlashCommand(line)).toBe(true);
    });
});
