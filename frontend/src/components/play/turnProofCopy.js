/** Plain-language labels for analyst extractions and recall hits. */

const STRIP_TYPES = new Set([
    'vitals_delta',
    'relation',
    'milestone',
    'attribute',
]);

function displayName(value, fallback = 'Someone') {
    const t = String(value || '').trim();
    return t || fallback;
}

function humanItemId(attr) {
    return String(attr || '')
        .replace(/^inventory\./i, '')
        .replace(/_/g, ' ')
        .trim();
}

function isTruthyFlag(value) {
    return value === true || value === 1 || value === 'true' || value === '1';
}

function isFalsyFlag(value) {
    return value === false || value === 0 || value === 'false' || value === 'none' || value === '';
}

/**
 * One consumer-facing sentence for a committed extraction, or empty if it should stay hidden.
 */
export function formatProofExtraction(ext) {
    const t = ext?.type;
    if (t === 'vitals_delta') {
        const who = displayName(ext.entity);
        const sev = String(ext.impact_severity || 'hit').replace(/_/g, ' ');
        const cond = ext.condition_applied && ext.condition_applied !== 'none'
            ? ` ${who} is now ${ext.condition_applied}.`
            : '';
        return `${who} took a ${sev} hit.${cond}`.trim();
    }
    if (t === 'relation') {
        const pred = String(ext.predicate || 'is tied to').replace(/_/g, ' ');
        return `${displayName(ext.subject)} ${pred} ${displayName(ext.object, 'someone')}.`;
    }
    if (t === 'milestone') {
        return String(ext.content || '').replace(/\s+/g, ' ').trim();
    }
    if (t === 'attribute') {
        const attr = String(ext.attribute || '');
        const who = displayName(ext.entity);
        const next = ext.new_value;
        if (attr.startsWith('inventory.')) {
            const item = humanItemId(attr) || 'item';
            if (isFalsyFlag(next)) return `${who} no longer has the ${item}.`;
            if (isTruthyFlag(next)) return `${who} now has the ${item}.`;
            return `${who}'s ${item} is now ${next}.`;
        }
        if (attr === 'location.current' || attr.startsWith('location.')) {
            return `${who} is at ${next}.`;
        }
        if (attr.startsWith('status.')) {
            const kind = attr.slice('status.'.length).replace(/_/g, ' ') || 'mood';
            return `${who}'s ${kind} is now ${next}.`;
        }
        const label = attr.replace(/[._]/g, ' ').trim() || 'state';
        return `${who}'s ${label} is now ${next}.`;
    }
    if (t === 'combat_state') {
        return ext.combat_active ? 'Fighting has started.' : 'Fighting has stopped.';
    }
    if (t === 'spawn_entity') {
        return `${displayName(ext.spawned_name || ext.entity_id, 'Someone')} has arrived.`;
    }
    if (t === 'despawn_entity') {
        return `${displayName(ext.despawned_name || ext.entity_id, 'Someone')} has left.`;
    }
    return '';
}

export function stripWorthyExtractions(diagnostics) {
    const pipeline = diagnostics?.analyst_pipeline || {};
    const rows = Array.isArray(pipeline.extractions) ? pipeline.extractions : [];
    return rows.filter((ext) => STRIP_TYPES.has(ext?.type));
}

function clipSnippet(text, max = 88) {
    const t = String(text || '').replace(/\s+/g, ' ').trim();
    if (!t) return '';
    if (t.length <= max) return t;
    return `${t.slice(0, Math.max(1, max - 1))}…`;
}

export function rememberedLines(diagnostics, { max = 2 } = {}) {
    const mem = diagnostics?.memory_retrieval || {};
    const hits = Array.isArray(mem.hits) ? mem.hits : [];
    const recallHits = Array.isArray(diagnostics?.recall?.selected) ? diagnostics.recall.selected : [];
    const lines = [];
    for (const hit of [...hits, ...recallHits]) {
        const snippet = clipSnippet(hit?.snippet);
        if (!snippet) continue;
        const turn = hit.turn_number != null ? `From earlier (turn ${hit.turn_number}): ` : '';
        lines.push(`${turn}${snippet}`);
        if (lines.length >= max) break;
    }
    if (!lines.length) {
        const n = Number(mem.hit_count ?? mem.bm25_hits ?? 0);
        if (Number.isFinite(n) && n > 0) {
            lines.push(
                n === 1
                    ? 'Brought back one earlier moment from this chat.'
                    : `Brought back ${n} earlier moments from this chat.`,
            );
        }
    }
    return lines.slice(0, max);
}

export function changedLines(diagnostics, { max = 2 } = {}) {
    const lines = [];
    for (const ext of stripWorthyExtractions(diagnostics)) {
        const line = formatProofExtraction(ext);
        if (!line) continue;
        lines.push(line);
        if (lines.length >= max) break;
    }
    return lines;
}

export function emptyTurnProof() {
    return { changed: [], remembered: [] };
}

export function buildPlayTurnProof(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') return emptyTurnProof();
    return {
        changed: changedLines(diagnostics, { max: 2 }),
        remembered: rememberedLines(diagnostics, { max: 2 }),
    };
}

export function proofHasContent(proof) {
    return Boolean(proof?.changed?.length || proof?.remembered?.length);
}
