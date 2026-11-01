/** Phone Play “Around” sheet index — maps to existing wing tabs. */
export const PLAY_AROUND_SECTIONS = [
    { id: 'cast', label: 'Cast', wing: 'left', tab: 'social' },
    { id: 'you', label: 'You', wing: 'right', tab: 'vitals' },
    { id: 'look', label: 'Look', wing: 'left', tab: 'ambiance' },
    { id: 'lore', label: 'Lore', wing: 'left', tab: 'atlas' },
    { id: 'rules', label: 'Rules', wing: 'left', tab: 'hard-rules' },
    { id: 'god', label: 'God (Sandbox)', wing: 'left', tab: 'god' },
    { id: 'past', label: 'Past', wing: 'right', tab: 'history' },
    { id: 'sample', label: 'Sample', wing: 'right', tab: 'settings' },
    { id: 'logs', label: 'Logs', wing: 'right', tab: 'memory' },
    { id: 'find', label: 'Find in chat', action: 'find' },
    { id: 'help', label: 'Help', action: 'help' },
];

export function playAroundTitle(wing, tab) {
    const hit = PLAY_AROUND_SECTIONS.find((s) => s.wing === wing && s.tab === tab);
    return hit?.label || 'Around';
}
