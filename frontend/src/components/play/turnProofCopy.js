/** Plain-language labels for analyst extractions and recall hits. */

const STRIP_TYPES = new Set([
    'vitals_delta',
    'relation',
    'milestone',
    'complete_agenda',
    'attribute',
    'time_skip',
    'combat_state',
    'spawn_entity',
    'despawn_entity',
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

function isQueuedStub(pipeline) {
    if (!pipeline || typeof pipeline !== 'object') return false;
    const reason = String(pipeline.reason || '');
    const status = String(pipeline.status || '');
    return Boolean(pipeline.deferred && (reason === 'queued_background' || status === 'pending' || !status));
}

function extractionIsCommitted(ext) {
    if (!ext || typeof ext !== 'object') return false;
    if (ext.committed === false) return false;
    if (ext.committed === true) return true;
    // Legacy rows without a committed flag still count if they have a type.
    return Boolean(ext.type);
}

export function formatTimeSkipLine(payload) {
    if (!payload || typeof payload !== 'object') return '';
    const label = String(payload.label || '').trim();
    const weekday = String(payload.weekday || '').trim();
    if (label && (weekday || label.includes(','))) {
        return `Time skipped to ${label}.`;
    }
    if (label) return `Time skip: ${label}`;
    const mins = Number(payload.minutes_passed);
    if (!Number.isFinite(mins) || mins <= 0) return '';
    const dayMins = 24 * 60;
    if (mins >= dayMins && mins % dayMins === 0) {
        const days = mins / dayMins;
        return `Time skip: ${days} day${days === 1 ? '' : 's'}.`;
    }
    if (mins >= 60 && mins % 60 === 0) {
        const hours = mins / 60;
        return `Time skip: ${hours} hour${hours === 1 ? '' : 's'}.`;
    }
    return `Time skip: ${mins} min.`;
}

/**
 * One consumer-facing sentence for a committed extraction, or empty if it should stay hidden.
 */
export function formatProofExtraction(ext) {
    const t = ext?.type;
    if (t === 'time_skip') {
        return formatTimeSkipLine(ext);
    }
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
    if (t === 'complete_agenda') {
        const who = displayName(ext.entity);
        const key = String(ext.agenda_key || '').replace(/_/g, ' ').trim();
        const detail = String(ext._milestone_content || ext.evidence || '').replace(/\s+/g, ' ').trim();
        if (detail) return detail;
        return key ? `${who} finished arc: ${key}.` : `${who} finished a story goal.`;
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
    if (isQueuedStub(pipeline)) return [];
    const rows = Array.isArray(pipeline.extractions) ? pipeline.extractions : [];
    return rows.filter((ext) => STRIP_TYPES.has(ext?.type) && extractionIsCommitted(ext));
}

function clipSnippet(text, max = 88) {
    const t = String(text || '').replace(/\s+/g, ' ').trim();
    if (!t) return '';
    if (t.length <= max) return t;
    return `${t.slice(0, Math.max(1, max - 1))}…`;
}

function normalizeRecallText(text) {
    return String(text || '')
        .replace(/\[([^\]]+)\]/g, '$1')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
}

function snippetIsCurrentInput(snippet, userInput) {
    const needle = normalizeRecallText(userInput);
    const hay = normalizeRecallText(snippet);
    if (!needle || !hay) return false;
    if (hay === needle) return true;
    if (needle.length >= 12 && hay.includes(needle.slice(0, 80))) return true;
    if (hay.length >= 12 && needle.includes(hay.slice(0, 80))) return true;
    return false;
}

export function rememberedLines(diagnostics, { max = 2, userInput = '' } = {}) {
    const mem = diagnostics?.memory_retrieval || {};
    const hits = Array.isArray(mem.hits) ? mem.hits : [];
    const recallHits = Array.isArray(diagnostics?.recall?.selected) ? diagnostics.recall.selected : [];
    const hitCount = Number(mem.hit_count ?? 0);
    if (!(hitCount > 0) && hits.length === 0 && recallHits.length === 0) {
        return [];
    }
    const lines = [];
    for (const hit of [...hits, ...recallHits]) {
        const raw = String(hit?.snippet || '').trim();
        if (!raw) continue;
        if (snippetIsCurrentInput(raw, userInput)) continue;
        const snippet = clipSnippet(raw);
        if (!snippet) continue;
        const turn = hit.turn_number != null ? `From earlier (turn ${hit.turn_number}): ` : '';
        lines.push(`${turn}${snippet}`);
        if (lines.length >= max) break;
    }
    return lines.slice(0, max);
}

export function changedLines(diagnostics, { max = 2 } = {}) {
    const lines = [];
    const skipLine = formatTimeSkipLine(diagnostics?.explicit_time_skip);
    if (skipLine) lines.push(skipLine);
    const loc = diagnostics?.explicit_location_move;
    if (loc && typeof loc === 'object') {
        const label = String(loc.label || '').trim();
        if (label) lines.push(`Now at ${label}.`);
    }
    for (const ext of stripWorthyExtractions(diagnostics)) {
        const line = formatProofExtraction(ext);
        if (!line) continue;
        if (lines.includes(line)) continue;
        lines.push(line);
        if (lines.length >= max) break;
    }
    return lines.slice(0, max);
}

export function emptyTurnProof() {
    return { changed: [], remembered: [] };
}

export function buildPlayTurnProof(diagnostics, opts = {}) {
    if (!diagnostics || typeof diagnostics !== 'object') return emptyTurnProof();
    return {
        changed: changedLines(diagnostics, { max: 2 }),
        remembered: rememberedLines(diagnostics, { max: 2, userInput: opts.userInput || '' }),
    };
}

export function proofHasContent(proof) {
    return Boolean(proof?.changed?.length || proof?.remembered?.length);
}
