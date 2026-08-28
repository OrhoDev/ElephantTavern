/** Lightweight turn feedback above the input — not the Diagnostics wing. */

export function playRailHintsFromDiagnostics(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') {
        return { diagnostics: false, cast: false };
    }
    const rail = Array.isArray(diagnostics.turn_rail) ? diagnostics.turn_rail : [];
    const occupancy = rail.find((chip) => chip?.id === 'occupancy');
    const cast = Boolean(occupancy?.ran && occupancy?.reason === 'arrived');
    const hasDiag = Boolean(
        diagnostics.analyst_pipeline
        || diagnostics.turn_rail
        || diagnostics.llm_routes
        || diagnostics.memory_retrieval,
    );
    return { diagnostics: hasDiag, cast };
}

export function buildPlayTurnStatusLines(diagnostics) {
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

    const rejections = diagnostics?.npc_technique_rejections;
    if (Array.isArray(rejections) && rejections.length) {
        const n = rejections.length;
        lines.push(`${n} technique${n === 1 ? '' : 's'} refused`);
    }

    const routes = Array.isArray(diagnostics?.llm_routes) ? diagnostics.llm_routes : [];
    const fallbacks = routes.filter((r) => r && r.fallback_used && r.provider);
    if (fallbacks.length) {
        const bits = fallbacks.map((r) => {
            const stage = String(r.stage || 'llm');
            const who = r.model ? `${r.provider}/${r.model}` : String(r.provider);
            return `${stage} → ${who}`;
        });
        lines.push(`Fell back: ${bits.join('; ')}`);
    } else {
        const narrator = routes.find((r) => r && r.stage === 'narrator' && r.provider);
        if (narrator) {
            lines.push(narrator.model ? `${narrator.provider}/${narrator.model}` : String(narrator.provider));
        }
    }

    return lines;
}

export default function PlayTurnStatus({ lines = [] }) {
    const visibleLines = (lines || []).filter((l) => l && String(l).trim());
    if (!visibleLines.length) return null;
    return (
        <div className="play-turn-status" role="status" aria-live="polite">
            {visibleLines.map((line, i) => (
                <span key={`${i}-${line}`} className="play-turn-status__line">
                    {line}
                </span>
            ))}
        </div>
    );
}
