import { describe, expect, it } from 'vitest';
import { SLASH_COMMANDS } from './slashCommands';

describe('SLASH_COMMANDS', () => {
    it('lists /stat and /pass', () => {
        const cmds = SLASH_COMMANDS.map((c) => c.command);
        expect(cmds).toContain('/stat');
        expect(cmds).toContain('/pass');
    });
});
