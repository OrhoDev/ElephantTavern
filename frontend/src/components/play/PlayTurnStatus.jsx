/** User-visible turn depth feedback — not Diagnostics. */

const OCCUPANCY_LABELS = {
    arrived: 'Arrived',
    same_site: 'Same site',
    combat: 'Combat',
    off: 'Off',
};

const ANALYST_LABELS = {
    deferred: 'Queued',
    world: 'World graph',
    sandbox: 'Sandbox',
    skipped: 'Skipped',
};

export function railChipLabel(chip) {
    if (!chip || typeof chip !== 'object') return '';
    const id = String(chip.id || '');
    const reason = String(chip.reason || '');
    const detail = String(chip.detail || '').trim();
    if (id === 'occupancy') {
        if (reason === 'arrived') {
            return detail ? `Arrived: ${detail}` : 'Arrived';
        }
        return OCCUPANCY_LABELS[reason] || 'Off';
    }
    if (id === 'referee') {
        if (reason === 'blocked') return 'Blocked';
        if (reason === 'social') return 'Skipped · social';
        if (chip.ran) return 'Ran';
        return 'Skipped';
    }
    if (id === 'intent') {
        return chip.ran ? 'Ran' : 'Skipped';
    }
    if (id === 'narration') {
        return chip.ran ? 'Ran' : 'Failed';
    }
    if (id === 'analyst') {
        return ANALYST_LABELS[reason] || (chip.ran ? 'World graph' : 'Skipped');
    }
    return reason || id;
}

export function railChipTitle(id) {
    const titles = {
        occupancy: 'Occupancy',
        referee: 'Referee',
        intent: 'Intent',
        narration: 'Narration',
        analyst: 'Analyst',
    };
    return titles[id] || id;
}

export function buildPlayTurnRailChips(diagnostics) {
    const rail = Array.isArray(diagnostics?.turn_rail) ? diagnostics.turn_rail : [];
    return rail
        .filter((chip) => chip && typeof chip === 'object' && chip.id)
        .map((chip) => ({
            id: String(chip.id),
            label: railChipLabel(chip),
            title: railChipTitle(chip.id),
            ran: Boolean(chip.ran),
            reason: String(chip.reason || ''),
        }));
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

export default function PlayTurnStatus({ chips = [], lines = [] }) {
    const visibleLines = (lines || []).filter((l) => l && String(l).trim());
    const visibleChips = (chips || []).filter((c) => c && c.label);
    if (!visibleChips.length && !visibleLines.length) return null;
    return (
        <div className="play-turn-status" role="status" aria-live="polite">
            {visibleChips.length > 0 && (
                <div className="play-turn-status__chips">
                    {visibleChips.map((chip) => (
                        <span
                            key={chip.id}
                            className={`play-turn-status__chip${chip.ran ? '' : ' is-muted'}`}
                            title={`${chip.title}: ${chip.label}`}
                        >
                            <span className="play-turn-status__chip-title">{chip.title}</span>
                            <span className="play-turn-status__chip-label">{chip.label}</span>
                        </span>
                    ))}
                </div>
            )}
            {visibleLines.map((line, i) => (
                <span key={`${i}-${line}`} className="play-turn-status__line">
                    {line}
                </span>
            ))}
        </div>
    );
}
