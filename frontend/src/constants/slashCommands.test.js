import { describe, expect, it } from 'vitest';
import { SLASH_COMMANDS } from './slashCommands';

describe('SLASH_COMMANDS', () => {
    it('lists /stat and /pass', () => {
        const cmds = SLASH_COMMANDS.map((c) => c.command);
        expect(cmds).toContain('/stat');
        expect(cmds).toContain('/pass');
        expect(cmds).toContain('/mood');
        expect(cmds).toContain('/rel');
        expect(cmds).toContain('/place');
        expect(cmds).toContain('/combat');
    });
});
