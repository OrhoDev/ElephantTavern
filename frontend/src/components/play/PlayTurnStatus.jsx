/** User-visible turn depth feedback — not Diagnostics. */

export function buildPlayTurnStatusLines(diagnostics, { stateUpdated = false } = {}) {
    const lines = [];
    const mem = diagnostics?.memory_retrieval;
    const hitCount = Number(mem?.bm25_hits ?? 0);
    if (hitCount > 0) {
        lines.push(`Recalled ${hitCount} ${hitCount === 1 ? 'memory' : 'memories'}`);
    }

    const nce = diagnostics?.nce;
    const forced = Array.isArray(nce?.intent_forced) ? nce.intent_forced : [];
    if (forced.length) {
        const label = forced.slice(0, 2).join(', ');
        lines.push(`NCE: ${label}${forced.length > 2 ? '…' : ''} lore loaded`);
    } else {
        const prefetch = diagnostics?.nce_intent_prefetch;
        const matched = Array.isArray(prefetch?.matched) ? prefetch.matched : [];
        if (matched.length) {
            const names = matched
                .map((m) => String(m.title || m.entry_id || '?').trim())
                .filter(Boolean)
                .slice(0, 2);
            if (names.length) lines.push(`NCE: ${names.join(', ')}`);
        }
    }

    if (stateUpdated) lines.push('World state updated');
    return lines;
}

export default function PlayTurnStatus({ lines = [] }) {
    const visible = (lines || []).filter((l) => l && String(l).trim());
    if (!visible.length) return null;
    return (
        <div className="play-turn-status" role="status" aria-live="polite">
            {visible.map((line, i) => (
                <span key={`${i}-${line}`} className="play-turn-status__line">
                    {line}
                </span>
            ))}
        </div>
    );
}
