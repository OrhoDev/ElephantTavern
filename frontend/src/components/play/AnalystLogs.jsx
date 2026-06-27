import { useState } from 'react';
import { collectRawModelOutput } from '../../utils/dialoguePlaceholders';
import { joinList, joinMeta } from '../../utils/inlineText';

const SYSTEM_LABELS = {
    inventory: 'Inventory',
    techniques: 'Techniques',
    npc_intent: 'NPC intent',
    rules_validation: 'Rules validation',
    analyst: 'Analyst',
    memory: 'Memory',
    referenced_entities: 'Referenced entities',
    referenced_entities_semantic: 'Referenced entities (semantic)',
};

const STAGE_LABELS = {
    referee: 'Referee',
    intent: 'Intent',
    narrator: 'Narrator',
    analyst: 'Analyst',
};

function formatSystemsSummary(diagnostics) {
    const systems = diagnostics?.systems;
    if (!systems || typeof systems !== 'object') return null;
    const rows = Object.entries(SYSTEM_LABELS).map(([key, label]) => {
        const on = systems[key] !== false;
        return `${label}: ${on ? 'on' : 'off'}`;
    });
    const mode = String(diagnostics?.chat_mode || '').trim();
    if (mode) rows.unshift(`Mode: ${mode}`);
    return joinList(rows);
}

function formatPromptBuildTiming(diagnostics) {
    const pb = diagnostics?.prompt_build_ms;
    if (!pb || typeof pb !== 'object') return null;
    const order = [
        ['profiles_ms', 'Profiles'],
        ['retrieval_ms', 'RAG/NCE/dialogue'],
        ['memory_ms', 'Memory/recall'],
        ['referenced_entities_ms', 'Referenced entities'],
        ['assembly_ms', 'String assembly'],
    ];
    const parts = order
        .filter(([k]) => pb[k] != null)
        .map(([k, label]) => `${label}: ${pb[k]}ms`);
    return parts.length ? parts.join(' · ') : null;
}

function formatStageTiming(diagnostics) {
    const t = diagnostics?.stage_timing_ms;
    if (!t || typeof t !== 'object') return null;
    const order = [
        ['pre_narration_llm_ms', 'Pre-narration LLM (wall)'],
        ['referee_ms', 'Referee'],
        ['intent_ms', 'Intent'],
        ['prompt_assembly_ms', 'Prompt assembly'],
        ['narrator_llm_ms', 'Narrator LLM'],
        ['narration_ms', 'Narrator (total)'],
        ['sync_math_ms', 'State sync'],
        ['post_turn_ms', 'Post-turn'],
        ['total_ms', 'Total (blocking)'],
    ];
    const parts = order
        .filter(([k]) => t[k] != null)
        .map(([k, label]) => `${label}: ${t[k]}ms`);
    if (!parts.length) return null;
    const deferred = diagnostics?.analyst_pipeline?.deferred;
    if (deferred) parts.push('Analyst: deferred (background)');
    return parts.join(' · ');
}

function formatStageSummary(diagnostics) {
    const stages = diagnostics?.llm_stages;
    if (!stages || typeof stages !== 'object') return null;
    const skip = {
        referee: diagnostics?.referee_skip,
        intent: diagnostics?.intent_skip,
        analyst: diagnostics?.analyst_skip,
    };
    return Object.entries(STAGE_LABELS).map(([key, label]) => {
        const ran = stages[key] === true;
        if (ran) return `${label}: ran`;
        const reason = String(skip[key]?.reason || 'skipped').trim();
        return `${label}: skipped (${reason})`;
    }).join('; ');
}

const PROMPT_BLOCK_LABELS = {
    context_manifest: 'Context manifest',
    world_context: 'World context',
    logic_constraints: 'Logic constraints',
    session_snapshot: 'Session snapshot',
    current_state: 'Current state',
    active_entities: 'Active entities',
    player_feedback: 'Player feedback',
    history: 'History',
    user_action: 'User action',
    turn_frame: 'Turn frame',
    resolved_npc_actions: 'NPC actions',
    ensemble_examples: 'Examples',
    memory_context: 'Memory',
    recall_context: 'Recall',
    immediate_lore: 'Immediate lore',
    referenced_entities: 'Referenced entities (Lane R)',
};

function formatReferencedEntitiesSummary(debug) {
    if (!debug || typeof debug !== 'object' || debug.enabled === false) return null;
    const hits = Array.isArray(debug.hits) ? debug.hits : [];
    if (!hits.length && !debug.lexical_count && !debug.fts_count) {
        return debug.reason ? `Lane R: ${debug.reason}` : 'Lane R: no matches';
    }
    const parts = hits.map((h) => {
        const kind = String(h.kind || '?');
        const matched = String(h.matched || h.id || '?');
        const src = String(h.source || '');
        return `${kind}:${matched}${src ? ` (${src})` : ''}`;
    });
    const meta = [];
    if (debug.semantic_used) meta.push('semantic fallback');
    if (typeof debug.chars_used === 'number') meta.push(`${debug.chars_used} chars`);
    const suffix = meta.length ? ` (${joinList(meta)})` : '';
    return `Lane R: ${parts.join(', ') || 'no hits'}${suffix}`;
}

function formatNceLaneSummary(diagnostics) {
    const nce = diagnostics?.nce;
    const prefetch = diagnostics?.nce_intent_prefetch;
    const mutes = diagnostics?.nce_muted_entries;
    const parts = [];
    if (nce && typeof nce === 'object') {
        const forced = Array.isArray(nce.intent_forced) ? nce.intent_forced : [];
        const selected = Array.isArray(nce.selected) ? nce.selected : [];
        const hitTypes = selected.map((s) => String(s.hit_type || '')).filter(Boolean);
        const intentHits = hitTypes.filter((t) => t === 'intent').length;
        if (forced.length) parts.push(`intent-boost: ${forced.join(', ')}`);
        else if (intentHits) parts.push(`intent hits: ${intentHits}`);
        const muted = Array.isArray(nce.muted_entries) ? nce.muted_entries : [];
        if (muted.length) parts.push(`muted this turn: ${muted.length}`);
        if (nce.reason && nce.reason !== 'ok') parts.push(String(nce.reason));
        else if (selected.length) parts.push(`${selected.length} chunk(s)`);
    }
    if (prefetch?.matched?.length) {
        const names = prefetch.matched.map((m) => String(m.title || m.entry_id || '?')).slice(0, 4);
        parts.push(`prefetch → ${names.join(', ')}`);
    }
    if (mutes && typeof mutes === 'object' && Object.keys(mutes).length) {
        parts.push(`session mutes: ${Object.keys(mutes).length}`);
    }
    return parts.length ? `NCE: ${parts.join(' · ')}` : null;
}

import { API_BASE } from '../../utils/apiBase';

export default function AnalystLogs({ diagnostics }) {
    const [reverted, setReverted] = useState({});
    const [reverting, setReverting] = useState({});

    if (!diagnostics) return <div className="analyst-logs-empty">No active diagnostics.</div>;

    const pipeline = diagnostics.analyst_pipeline || {};
    const agendas = diagnostics.agenda_tick || [];
    const fullRawDump = collectRawModelOutput(diagnostics);
    const systemsSummary = formatSystemsSummary(diagnostics);
    const stageSummary = formatStageSummary(diagnostics);
    const stageTiming = formatStageTiming(diagnostics);
    const promptBuildTiming = formatPromptBuildTiming(diagnostics);
    const referencedSummary = formatReferencedEntitiesSummary(diagnostics.referenced_entities);
    const nceSummary = formatNceLaneSummary(diagnostics);
    const waterfallError = diagnostics.waterfall_error ? String(diagnostics.waterfall_error).trim() : '';
    const promptBlocks = diagnostics.prompt_blocks && typeof diagnostics.prompt_blocks === 'object'
        ? Object.entries(diagnostics.prompt_blocks).filter(([, v]) => v != null && String(v).trim())
        : [];

    const handleRevert = async (ext, idx) => {
        const key = `${idx}`;
        setReverting((r) => ({ ...r, [key]: true }));
        try {
            const body = ext.type === 'relation'
                ? { entity_name: ext.subject, predicate: ext.predicate, object_name: ext.object }
                : { entity_name: ext.entity, attribute: ext.attribute };
            const res = await fetch(`${API_BASE}/api/memory/analyst/revert`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            const data = await res.json();
            if (res.ok && data.status === 'reverted') {
                setReverted((r) => ({ ...r, [key]: true }));
            }
        } catch { /* ignore */ }
        setReverting((r) => ({ ...r, [key]: false }));
    };

    const renderExtraction = (ext, idx) => {
        const isRelation = ext.type === 'relation';
        const key = `${idx}`;
        const isReverted = reverted[key];
        const isReverting = reverting[key];

        return (
            <div
                key={idx}
                className={`extraction-card ${isReverted ? 'reverted' : ext.committed ? 'committed' : 'flagged'} ${isRelation ? 'relation' : 'attribute'}`}
            >
                <div className="extraction-main">
                    {isRelation ? (
                        <>
                            <span className="ext-subject">{ext.subject}</span>
                            <span className="ext-predicate">{ext.predicate}</span>
                            <span className="ext-object">{ext.object}</span>
                            {ext.valence && (
                                <span className={`ext-valence ${ext.valence}`}>
                                    {ext.valence === 'positive' ? '++' : '--'}
                                </span>
                            )}
                        </>
                    ) : (
                        <>
                            <span className="ext-entity">{ext.entity}</span>
                            <span className="ext-attr">{ext.attribute}</span>
                            <span className="ext-arrow">→</span>
                            <span className="ext-val">{String(ext.new_value)}</span>
                        </>
                    )}
                </div>
                <div className="extraction-meta">
                    <span className="ext-conf">{(ext.confidence * 100).toFixed(0)}% Conf</span>
                    <span className={`ext-status status-${ext.validation_status}`}>
                        {ext.validation_status?.toUpperCase()}
                    </span>
                    {ext.flag && <span className="ext-flag">[{ext.flag.replace(/_/g, ' ')}]</span>}
                    {ext.memo && <div className="ext-memo">"{ext.memo}"</div>}
                    {ext.committed && !isReverted && (
                        <button
                            className="ext-revert-btn"
                            onClick={() => handleRevert(ext, idx)}
                            disabled={isReverting}
                            title="Undo this state change"
                        >
                            {isReverting ? '…' : 'Revert'}
                        </button>
                    )}
                    {isReverted && <span className="ext-reverted-badge">Reverted</span>}
                </div>
            </div>
        );
    };

    return (
        <div className="analyst-logs">
            {systemsSummary || stageSummary || stageTiming || nceSummary || referencedSummary || waterfallError ? (
                <section className="analyst-section">
                    <header className="analyst-header">
                        <span className="analyst-title">Pipeline</span>
                    </header>
                    {waterfallError ? (
                        <div className="analyst-muted" style={{ color: 'var(--danger, #c44)' }}>
                            Budget: {waterfallError}
                        </div>
                    ) : null}
                    {systemsSummary ? (
                        <div className="analyst-muted">{systemsSummary}</div>
                    ) : null}
                    {stageSummary ? (
                        <div className="analyst-muted" style={{ marginTop: systemsSummary ? '0.35rem' : 0 }}>
                            {stageSummary}
                        </div>
                    ) : null}
                    {stageTiming ? (
                        <div className="analyst-muted" style={{ marginTop: '0.35rem' }}>
                            Timing: {stageTiming}
                        </div>
                    ) : null}
                    {promptBuildTiming ? (
                        <div className="analyst-muted" style={{ marginTop: '0.35rem' }}>
                            Prompt build: {promptBuildTiming}
                        </div>
                    ) : null}
                    {nceSummary ? (
                        <div className="analyst-muted" style={{ marginTop: '0.35rem' }}>
                            {nceSummary}
                        </div>
                    ) : null}
                    {referencedSummary ? (
                        <div className="analyst-muted" style={{ marginTop: (systemsSummary || stageSummary) ? '0.35rem' : 0 }}>
                            {referencedSummary}
                        </div>
                    ) : null}
                </section>
            ) : null}
            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">Raw model output</span>
                </header>
                {!fullRawDump.trim() ? (
                    <div className="analyst-muted">No raw output this turn.</div>
                ) : (
                    <pre className="raw-model-output__body raw-model-output__body--wing">{fullRawDump}</pre>
                )}
            </section>

            {promptBlocks.length > 0 ? (
                <section className="analyst-section">
                    <header className="analyst-header">
                        <span className="analyst-title">Prompt sections</span>
                    </header>
                    <div className="agenda-list">
                        {promptBlocks.map(([key, value]) => (
                            <details key={key} className="agenda-card">
                                <summary className="agenda-main" style={{ cursor: 'pointer' }}>
                                    <span className="agenda-entity">
                                        {PROMPT_BLOCK_LABELS[key] || String(key).replace(/_/g, ' ')}
                                    </span>
                                </summary>
                                <pre className="offscreen-text raw-model-output__stage">{String(value)}</pre>
                            </details>
                        ))}
                    </div>
                </section>
            ) : null}

            <section className="analyst-section">
                <header className="analyst-header">
                    <div className="analyst-header-left">
                        <span className="analyst-title">State analyst</span>
                    </div>
                    <span className={`analyst-status ${pipeline.status === 'completed' ? 'status-ok' : 'status-skip'}`}>
                        {pipeline.status || 'SKIPPED'}
                    </span>
                </header>

                {pipeline.classification ? (
                    <div className="analyst-classification">
                        <div className="class-node">
                            <span className="class-label">Relevance</span>
                            <span className={`class-value ${pipeline.classification.state_relevant ? 'yes' : 'no'}`}>
                                {pipeline.classification.state_relevant ? 'RELEVANT' : 'FLAVOR'}
                            </span>
                        </div>
                        <div className="class-node">
                            <span className="class-label">Categories</span>
                            <span className="class-value">
                                {joinList(pipeline.classification.categories || [])}
                            </span>
                        </div>
                    </div>
                ) : null}

                <div className="analyst-extractions">
                    {pipeline.extractions && pipeline.extractions.length > 0 ? (
                        pipeline.extractions.map(renderExtraction)
                    ) : (
                        <div className="analyst-muted">No extractions.</div>
                    )}
                </div>
            </section>

            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">NPC agendas</span>
                </header>
                <div className="agenda-list">
                    {agendas.length > 0 ? (
                        agendas.map((ag, idx) => (
                            <div key={idx} className="agenda-card">
                                <div className="agenda-main">
                                    <span className="agenda-entity">{ag.entity}</span>
                                    <span className="agenda-goal">{ag.goal}</span>
                                </div>
                                <div className="agenda-progress-row">
                                    <div className="agenda-bar-bg">
                                        <div
                                            className="agenda-bar-fill"
                                            style={{ width: `${ag.new_progress * 100}%` }}
                                        />
                                    </div>
                                    <span className="agenda-percent">{(ag.new_progress * 100).toFixed(0)}%</span>
                                    {ag.resolved && <span className="agenda-resolved">Goal reached</span>}
                                </div>
                                {ag.offscreen_event ? (
                                    <div className="agenda-offscreen">
                                        <span className="offscreen-label">WORLD EVENT:</span>
                                        <span className="offscreen-text">{ag.offscreen_event}</span>
                                    </div>
                                ) : null}
                            </div>
                        ))
                    ) : (
                        <div className="analyst-muted">No NPC agendas.</div>
                    )}
                </div>
            </section>
        </div>
    );
}
