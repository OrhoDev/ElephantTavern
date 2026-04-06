/**
 * Build a lightweight “context rail” fact list from engine-visible state (UI only).
 */

export function buildMemoryFacts({ worldState, eventLog, characters, maxWorldLines = 14, maxEvents = 10 }) {
    const facts = [];

    if (worldState && String(worldState).trim()) {
        const lines = String(worldState)
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean)
            .slice(-maxWorldLines);
        lines.forEach((line, i) => {
            facts.push({
                id: `state-${i}-${line.slice(0, 24).replace(/\s+/g, '_')}`,
                kind: 'state',
                tag: 'State',
                label: line.length > 120 ? `${line.slice(0, 117)}…` : line,
                engineTurn: null,
            });
        });
    }

    if (Array.isArray(eventLog) && eventLog.length) {
        eventLog.slice(-maxEvents).forEach((ev, i) => {
            const detail = ev.detail || ev.type || '';
            const t = typeof ev.turn === 'number' ? ev.turn : 'x';
            facts.push({
                id: `event-${t}-${i}-${String(detail).slice(0, 12)}`,
                kind: 'event',
                tag: 'Event',
                label: detail.length > 140 ? `${detail.slice(0, 137)}…` : detail,
                engineTurn: typeof ev.turn === 'number' ? ev.turn : null,
            });
        });
    }

    if (Array.isArray(characters)) {
        characters.forEach((c, ci) => {
            const nm = c?.name || '?';
            const conds = c?.state?.conditions || [];
            conds.forEach((cond, j) => {
                facts.push({
                    id: `cond-${ci}-${j}-${String(cond).slice(0, 16)}`,
                    kind: 'condition',
                    tag: 'Condition',
                    label: `${nm}: ${cond}`,
                    engineTurn: null,
                });
            });
        });
    }

    return facts;
}

export function resolveTurnScrollIndex(turns, engineTurn) {
    if (engineTurn == null || !Array.isArray(turns)) return -1;
    return turns.findIndex((t) => (t.turn_count ?? t.turn) === engineTurn);
}
