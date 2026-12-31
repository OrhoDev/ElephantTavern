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
    'storyline',
]);

function displayName(value, fallback = 'Someone') {
    const t = String(value || '').trim();
    return t || fallback;
}

function humanItemId(attr) {
    let raw = String(attr || '')
        .replace(/^inventory\./i, '')
        .replace(/^session-/i, '')
        .trim();
    if (!raw) return '';
    // Title-case slug tokens: peanut_butter_sandwich → Peanut Butter Sandwich.
    return raw
        .replace(/[_-]+/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .replace(/\b\w/g, (ch) => ch.toUpperCase());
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
            const labeled = String(ext.label || ext.item_label || '').trim();
            const item = labeled
                ? labeled.replace(/\b\w/g, (ch) => ch.toUpperCase())
                : (humanItemId(attr) || 'item');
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
    if (t === 'storyline') {
        const title = String(ext.label || '').trim();
        if (!title) return ''; // too quiet to be named yet
        if (ext.effect === 'settled') return String(ext.outcome || '').trim() || `${title} is over.`;
        return `${title}: this ${ext.effect === 'worse' ? 'made it worse' : 'helped'}.`;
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

function placeMoveFromSource(source, { scene = '' } = {}) {
    if (!source || typeof source !== 'object') return null;
    const move = source.scene_move || source.explicit_location_move;
    if (!move || typeof move !== 'object') return null;
    const label = String(move.label || '').trim();
    if (!label) return null;
    const sceneNow = String(scene || '').trim();
    // Drop orphaned "Now at …" receipts when the draft/HUD scene rolled back.
    if (sceneNow && sceneNow.toLowerCase() !== label.toLowerCase()) return null;
    return move;
}

export function changedLines(diagnostics, { max = 2, scene = '' } = {}) {
    const lines = [];
    const skipLine = formatTimeSkipLine(diagnostics?.explicit_time_skip);
    if (skipLine) lines.push(skipLine);
    const loc = placeMoveFromSource(diagnostics, { scene });
    if (loc) {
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
        changed: changedLines(diagnostics, { max: 2, scene: opts.scene || '' }),
        remembered: rememberedLines(diagnostics, { max: 2, userInput: opts.userInput || '' }),
    };
}

export function proofHasContent(proof) {
    return Boolean(proof?.changed?.length || proof?.remembered?.length);
}

/** Prefer live diagnostics; fall back to the slim state_proof kept on older turns. */

export function resolveTurnStateProof(turn) {
    const scene = String(turn?.scene || '').trim();
    const diag = turn?.diagnostics;
    if (diag && typeof diag === 'object') {
        if (diag.analyst_pipeline || diag.explicit_time_skip || placeMoveFromSource(diag, { scene })) {
            return diag;
        }
    }
    const proof = turn?.state_proof;
    return proof && typeof proof === 'object' ? proof : null;
}

/**
 * Body for POST /api/memory/analyst/revert, or null when that route cannot clear the fact.
 * Attribute removals (falsy new_value) are not undoable — revert tombstones the key.
 */
export function buildAnalystRevertBody(ext) {
    if (!ext || typeof ext !== 'object' || !extractionIsCommitted(ext)) return null;
    const type = String(ext.type || '').trim().toLowerCase();
    if (type === 'relation') {
        const subject = String(ext.subject || '').trim();
        const predicate = String(ext.predicate || '').trim();
        const objectName = String(ext.object || '').trim();
        if (!subject || !predicate || !objectName) return null;
        return {
            entity_name: subject,
            predicate,
            object_name: objectName,
            extract_type: 'relation',
        };
    }
    if (type === 'secret_discover' || type === 'secret') {
        const secretId = String(ext.secret_id || ext.id || ext.attribute || '').trim();
        if (!secretId) return null;
        return {
            entity_name: String(ext.entity || ext.audience || '').trim(),
            secret_id: secretId,
            extract_type: 'secret',
        };
    }
    if (type === 'itinerary') {
        return {
            extract_type: 'itinerary',
            stop_id: String(ext.stop_id || ext.id || '').trim(),
        };
    }
    if (type === 'attribute') {
        const entity = String(ext.entity || '').trim();
        const attribute = String(ext.attribute || '').trim();
        if (!entity || !attribute) return null;
        if (isFalsyFlag(ext.new_value)) return null;
        return {
            entity_name: entity,
            attribute,
            extract_type: 'attribute',
        };
    }
    return null;
}

/**
 * Uncapped sheet-update rows for the composer turn receipt.
 * @returns {{ key: string, text: string, canUndo: boolean, revertBody: object|null }[]}
 */
export function buildTurnStateReceipt(source, { canUndo = false, scene = '' } = {}) {
    if (!source || typeof source !== 'object') return [];
    const pipeline = source.analyst_pipeline || {};
    if (isQueuedStub(pipeline)) return [];

    const rows = [];
    const skipLine = formatTimeSkipLine(source.explicit_time_skip);
    if (skipLine) {
        rows.push({
            key: 'explicit_time_skip',
            text: skipLine,
            canUndo: false,
            revertBody: null,
        });
    }
    const loc = placeMoveFromSource(source, { scene });
    if (loc) {
        const label = String(loc.label || '').trim();
        if (label) {
            rows.push({
                key: 'scene_move',
                text: `Now at ${label}.`,
                canUndo: false,
                revertBody: null,
            });
        }
    }

    let idx = 0;
    for (const ext of stripWorthyExtractions(source)) {
        const text = formatProofExtraction(ext);
        if (!text) continue;
        const revertBody = canUndo ? buildAnalystRevertBody(ext) : null;
        rows.push({
            key: `ext-${idx}-${ext.type || 'row'}`,
            text,
            canUndo: Boolean(revertBody),
            revertBody,
        });
        idx += 1;
    }
    return rows;
}

/** Keep a slim state_proof beside live diagnostics so draft switches keep the receipt. */
export function slimStateProofFromDiagnostics(diagnostics) {
    if (!diagnostics || typeof diagnostics !== 'object') return null;
    const pipe = diagnostics.analyst_pipeline && typeof diagnostics.analyst_pipeline === 'object'
        ? diagnostics.analyst_pipeline
        : {};
    const proof = {
        analyst_pipeline: {
            extractions: Array.isArray(pipe.extractions) ? pipe.extractions : [],
            deferred: Boolean(pipe.deferred),
            reason: String(pipe.reason || ''),
            status: String(pipe.status || ''),
        },
    };
    if (diagnostics.explicit_time_skip && typeof diagnostics.explicit_time_skip === 'object') {
        proof.explicit_time_skip = diagnostics.explicit_time_skip;
    }
    const place = placeMoveFromSource(diagnostics);
    if (place) {
        proof.scene_move = place;
        proof.explicit_location_move = {
            label: place.label,
            previous: place.previous,
            source: place.source,
        };
    }
    return proof;
}
