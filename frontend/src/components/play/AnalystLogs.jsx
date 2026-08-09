import { useState } from 'react';
import { collectRawModelOutput } from '../../utils/dialoguePlaceholders';
import { API_BASE } from '../../utils/apiBase';
import PulledContextPanel from './PulledContextPanel';

const STAGE_LABELS = {
    referee: 'Referee',
    intent: 'Intent',
    narrator: 'Narrator',
    analyst: 'Analyst',
};

function formatDprSummary(diagnostics) {
    const dpr = diagnostics?.dpr;
    if (!dpr || typeof dpr !== 'object') return null;
    const mode = dpr.mode === 'combat' ? 'Combat' : 'Social';
    const npcs = Number(dpr.npc_count ?? 0);
    const active = dpr.combat_active ? 'yes' : 'no';
    const tech = dpr.is_combat_move ? ' · technique used' : '';
    return `${mode} · ${npcs} NPC${npcs === 1 ? '' : 's'} · combat_active=${active}${tech}`;
}

function formatStageChips(diagnostics) {
    const stages = diagnostics?.llm_stages;
    if (!stages || typeof stages !== 'object') return [];
    const skip = {
        referee: diagnostics?.referee_skip,
        intent: diagnostics?.intent_skip,
        analyst: diagnostics?.analyst_skip,
    };
    return Object.entries(STAGE_LABELS).map(([key, label]) => {
        const ran = stages[key] === true;
        const reason = String(skip[key]?.reason || 'skipped').replace(/^dpr_/, '');
        return {
            key,
            label,
            ran,
            detail: ran ? 'ran' : reason,
        };
    });
}

function formatTimingSummary(diagnostics) {
    const t = diagnostics?.stage_timing_ms;
    if (!t || typeof t !== 'object') return null;
    const total = t.total_ms ?? t.narration_ms;
    const narrator = t.narrator_llm_ms;
    const parts = [];
    if (total != null) parts.push(`${total}ms total`);
    if (narrator != null) parts.push(`narrator ${narrator}ms`);
    const deferred = diagnostics?.analyst_pipeline?.deferred;
    if (deferred) parts.push('analyst background');
    return parts.length ? parts.join(' · ') : null;
}

function formatTokenSummary(diagnostics) {
    const tok = diagnostics?.turn_tokens || diagnostics?.token_totals_this_turn;
    if (!tok || typeof tok !== 'object') return null;
    const total = tok.total ?? ((tok.prompt || 0) + (tok.completion || 0));
    if (!total) return null;
    return `${total} tokens this turn`;
}

function formatExtractionLine(ext) {
    const t = ext?.type;
    if (t === 'combat_state') {
        const on = ext.combat_active ? 'ON' : 'OFF';
        return `Combat ${on}${ext.evidence ? ` — ${ext.evidence}` : ''}`;
    }
    if (t === 'vitals_delta') {
        return `${ext.entity}: ${ext.impact_severity || 'hit'}${ext.condition_applied ? ` (${ext.condition_applied})` : ''}`;
    }
    if (t === 'relation') {
        return `${ext.subject} → ${ext.predicate} → ${ext.object}`;
    }
    if (t === 'milestone') {
        return String(ext.content || 'milestone');
    }
    if (t === 'attribute') {
        return `${ext.entity} ${ext.attribute} → ${String(ext.new_value ?? '')}`;
    }
    if (t === 'spawn_entity') {
        return `Spawn ${ext.entity_id || ext.spawned_name || '?'}`;
    }
    if (t === 'despawn_entity') {
        return `Despawn ${ext.entity_id || ext.despawned_name || '?'}`;
    }
    return JSON.stringify(ext);
}

export default function AnalystLogs({ diagnostics }) {
    const [reverted, setReverted] = useState({});
    const [reverting, setReverting] = useState({});

    if (!diagnostics) {
        return <div className="analyst-logs-empty">No diagnostics for this turn yet.</div>;
    }

    const pipeline = diagnostics.analyst_pipeline || {};
    const extractions = Array.isArray(pipeline.extractions) ? pipeline.extractions : [];
    const agendas = diagnostics.agenda_tick || [];
    const dprSummary = formatDprSummary(diagnostics);
    const stageChips = formatStageChips(diagnostics);
    const timing = formatTimingSummary(diagnostics);
    const tokens = formatTokenSummary(diagnostics);
    const rawDump = collectRawModelOutput(diagnostics);
    const promptBlocks = diagnostics.prompt_blocks && typeof diagnostics.prompt_blocks === 'object'
        ? Object.entries(diagnostics.prompt_blocks).filter(([, v]) => v != null && String(v).trim())
        : [];
    const analystPending = pipeline.deferred && pipeline.status !== 'completed';
    const analystStatus = analystPending
        ? 'Background…'
        : (pipeline.status || (extractions.length ? 'Done' : 'Idle'));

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
        } catch {
            /* ignore */
        }
        setReverting((r) => ({ ...r, [key]: false }));
    };

    return (
        <div className="analyst-logs analyst-logs--simple">
            <section className="diag-summary">
                {dprSummary ? <div className="diag-summary__mode">{dprSummary}</div> : null}
                {stageChips.length ? (
                    <div className="diag-summary__stages">
                        {stageChips.map((chip) => (
                            <span
                                key={chip.key}
                                className={`diag-chip ${chip.ran ? 'diag-chip--on' : 'diag-chip--off'}`}
                                title={chip.detail}
                            >
                                {chip.label}
                                <span className="diag-chip__sub">{chip.ran ? '✓' : '—'}</span>
                            </span>
                        ))}
                    </div>
                ) : null}
                {(timing || tokens) ? (
                    <div className="diag-summary__meta">
                        {[timing, tokens].filter(Boolean).join(' · ')}
                    </div>
                ) : null}
                {diagnostics.waterfall_error ? (
                    <div className="diag-summary__warn">Budget: {String(diagnostics.waterfall_error)}</div>
                ) : null}
            </section>

            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">State updates</span>
                    <span className={`analyst-status ${analystPending ? 'status-skip' : 'status-ok'}`}>
                        {analystStatus}
                    </span>
                </header>
                {extractions.length === 0 ? (
                    <div className="analyst-muted">
                        {analystPending ? 'Analyst running in background…' : 'No state changes extracted.'}
                    </div>
                ) : (
                    <ul className="diag-extraction-list">
                        {extractions.map((ext, idx) => {
                            const key = `${idx}`;
                            const revertedRow = reverted[key];
                            const canRevert = ext.committed && !revertedRow
                                && (ext.type === 'relation' || ext.type === 'attribute');
                            return (
                                <li
                                    key={key}
                                    className={`diag-extraction-row ${ext.committed ? 'committed' : 'flagged'} ${revertedRow ? 'reverted' : ''}`}
                                >
                                    <span className="diag-extraction-type">{ext.type || 'change'}</span>
                                    <span className="diag-extraction-text">{formatExtractionLine(ext)}</span>
                                    {ext.flag ? (
                                        <span className="diag-extraction-flag">{ext.flag}</span>
                                    ) : null}
                                    {canRevert ? (
                                        <button
                                            type="button"
                                            className="ext-revert-btn"
                                            onClick={() => handleRevert(ext, idx)}
                                            disabled={reverting[key]}
                                        >
                                            {reverting[key] ? '…' : 'Revert'}
                                        </button>
                                    ) : null}
                                    {revertedRow ? <span className="ext-reverted-badge">Reverted</span> : null}
                                </li>
                            );
                        })}
                    </ul>
                )}
            </section>

            <PulledContextPanel diagnostics={diagnostics} />

            {agendas.length > 0 ? (
                <section className="analyst-section">
                    <header className="analyst-header">
                        <span className="analyst-title">NPC agendas</span>
                    </header>
                    <ul className="diag-agenda-list">
                        {agendas.map((ag, idx) => (
                            <li key={idx} className="diag-agenda-row">
                                <strong>{ag.entity}</strong>
                                <span>{ag.goal}</span>
                                <span className="diag-agenda-pct">{Math.round((ag.new_progress || 0) * 100)}%</span>
                            </li>
                        ))}
                    </ul>
                </section>
            ) : null}

            <details className="diag-details">
                <summary>Raw model output</summary>
                {!rawDump.trim() ? (
                    <div className="analyst-muted">No raw output stored.</div>
                ) : (
                    <pre className="raw-model-output__body raw-model-output__body--wing">{rawDump}</pre>
                )}
            </details>

            {promptBlocks.length > 0 ? (
                <details className="diag-details">
                    <summary>Prompt sections ({promptBlocks.length})</summary>
                    <div className="diag-prompt-blocks">
                        {promptBlocks.map(([key, value]) => (
                            <details key={key} className="diag-prompt-block">
                                <summary>{String(key).replace(/_/g, ' ')}</summary>
                                <pre className="raw-model-output__stage">{String(value)}</pre>
                            </details>
                        ))}
                    </div>
                </details>
            ) : null}
        </div>
    );
}
