export const SLASH_COMMANDS = [
    { command: '/help', description: 'All commands', syntax: '/help' },
    { command: '/spawn', description: 'Spawn character', syntax: '/spawn "CharacterName"' },
    { command: '/encounter', description: 'Force occupancy check (debug)', syntax: '/encounter optional hint' },
    { command: '/damage', description: 'Damage', syntax: '/damage amount character' },
    { command: '/heal', description: 'Heal', syntax: '/heal amount character' },
    { command: '/condition', description: 'Apply status', syntax: '/condition "effect" duration character' },
    { command: '/remove', description: 'Remove from scene', syntax: '/remove character' },
    { command: '/dead', description: 'Remove (alias)', syntax: '/dead character' },
    { command: '/use', description: 'Declare a named technique this turn', syntax: '/use TechniqueName optional action' },
    { command: '/ooc', description: 'Force narrator instruction (this turn)', syntax: '/ooc your instruction' },
    { command: '/summary', description: 'Refresh the extension summary', syntax: '/summary' },
    { command: '/good', description: 'Like narration (click again / undo to clear)', syntax: '/good [world] [N|@N] [undo] [refresh] optional note' },
    { command: '/bad', description: 'Dislike for style summary (click again / undo to clear)', syntax: '/bad [world] [N|@N] [undo] [refresh] optional note' },
    { command: '/give', description: 'Give item', syntax: '/give "Character Name" "Item name"' },
    { command: '/take', description: 'Take item', syntax: '/take "Character Name" item_id_or_name' },
    { command: '/inv', description: 'List inventory', syntax: '/inv  or  /inv CharacterName' },
    { command: '/ginv', description: 'Global inventory', syntax: '/ginv' },
    { command: '/gadd', description: 'Add global item', syntax: '/gadd "Item name"' },
    { command: '/guse', description: 'Use global item', syntax: '/guse "Item name"' },
    { command: '/time', description: 'Set time', syntax: '/time 14:30' },
    { command: '/day', description: 'Set day', syntax: '/day 3' },
    { command: '/location', description: 'Set the scene label', syntax: '/location Market square' },
    { command: '/scene', description: 'Set the scene label (alias)', syntax: '/scene Tavern' },
    { command: '/loc', description: 'Set the scene label (alias)', syntax: '/loc Tavern' },
    { command: '/place', description: "Set one character's place", syntax: '/place "Character" back room' },
    { command: '/mood', description: 'Retired — tone stays in the scene', syntax: '/mood' },
    { command: '/rel', description: 'Set a stance', syntax: '/rel "Subject" "Object" trusts optional memo' },
    { command: '/combat', description: 'Set combat', syntax: '/combat on' },
    { command: '/weekday', description: 'Set weekday', syntax: '/weekday fri' },
    { command: '/weather', description: 'Set weather', syntax: '/weather light rain' },
    { command: '/chapter', description: 'Turns per chapter', syntax: '/chapter 20' },
    { command: '/stat', description: 'Adjust a secondary stat', syntax: '/stat ce +5 character' },
    { command: '/pass', description: 'Advance clock', syntax: '/pass 8h' },
    { command: '/lock', description: 'Pin time or location', syntax: '/lock time' },
    { command: '/unlock', description: 'Release a pin', syntax: '/unlock time' },
];

export function getCombinedSlashCommands() {
    if (typeof window === 'undefined' || !window.SillyTavern?.slash_commands) {
        return SLASH_COMMANDS;
    }
    const existing = new Set(SLASH_COMMANDS.map((c) => c.command.toLowerCase()));
    const extra = [];
    for (const [name, obj] of Object.entries(window.SillyTavern.slash_commands)) {
        const cmd = `/${String(name).replace(/^\/+/, '')}`;
        const key = cmd.toLowerCase();
        if (existing.has(key)) continue;
        existing.add(key);
        extra.push({
            command: cmd,
            description: String(obj?.helpString || 'Extension command').slice(0, 80),
            syntax: cmd,
        });
    }
    return extra.length ? [...SLASH_COMMANDS, ...extra] : SLASH_COMMANDS;
}
