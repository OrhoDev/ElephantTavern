import { useState } from 'react';
import { collectRawModelOutput } from '../../utils/dialoguePlaceholders';
import { API_BASE } from '../../utils/apiBase';
import PulledContextPanel from './PulledContextPanel';
import { shouldShowCombatVitals } from '../../utils/combatVitals';

function budgetRows(waterfall) {
    if (!waterfall || typeof waterfall !== 'object') return [];
    return [
        { key: 'nce', label: 'NCE', value: waterfall.nce_budget },
        { key: 'memory', label: 'Memory', value: waterfall.memory_budget },
        { key: 'tech', label: 'Tech', value: waterfall.technique_budget },
        { key: 'cap', label: 'Cap', value: waterfall.total_cap },
    ].filter((row) => row.value != null && row.value !== '');
}

function formatBudgetNum(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return String(n);
    return Math.round(v).toLocaleString();
}

function resolveCombat(diagnostics, extractions) {
    const fromExt = [...extractions].reverse().find((e) => e?.type === 'combat_state');
    if (fromExt && typeof fromExt.combat_active === 'boolean') {
        return fromExt.combat_active ? 'On' : 'Off';
    }
    const dpr = diagnostics?.dpr;
    if (dpr && typeof dpr.combat_active === 'boolean') {
        return dpr.combat_active ? 'On' : 'Off';
    }
    return null;
}

function formatExtractionLine(ext) {
    const t = ext?.type;
    if (t === 'combat_state') {
        return `Combat ${ext.combat_active ? 'On' : 'Off'}`;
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

/** Internal analyst flags are not user-facing copy. */
function isInternalFlag(flag) {
    const f = String(flag || '').trim().toLowerCase();
    if (!f) return true;
    return (
        f === 'sandbox_only'
        || f === 'success'
        || f === 'ok'
        || f === 'committed'
        || f.startsWith('sandbox')
        || f.includes('validator')
        || f.includes('bypass')
    );
}

export default function AnalystLogs({
    diagnostics,
    characters = [],
    worldName = '',
    onOpenStudioCharacter,
}) {
    const [reverted, setReverted] = useState({});
    const [reverting, setReverting] = useState({});

    if (!diagnostics) {
        return <div className="analyst-logs-empty">No diagnostics for this turn yet.</div>;
    }

    const pipeline = diagnostics.analyst_pipeline || {};
    const extractions = Array.isArray(pipeline.extractions) ? pipeline.extractions : [];
    const agendas = Array.isArray(diagnostics.agenda_tick) ? diagnostics.agenda_tick : [];
    const combat = resolveCombat(diagnostics, extractions);
    const budget = budgetRows(diagnostics.waterfall);
    const rawDump = collectRawModelOutput(diagnostics);
    const promptBlocks = diagnostics.prompt_blocks && typeof diagnostics.prompt_blocks === 'object'
        ? Object.entries(diagnostics.prompt_blocks).filter(([, v]) => v != null && String(v).trim())
        : [];
    const analystPending = pipeline.deferred && pipeline.status !== 'completed';
    const showVitals = shouldShowCombatVitals(diagnostics);

    const stateUpdates = extractions.filter((ext) => ext?.type !== 'combat_state');
    const combatFromUpdates = extractions.filter((ext) => ext?.type === 'combat_state');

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
            <section className="diag-status-strip">
                <div className="diag-kv">
                    <span className="diag-kv__label">Combat</span>
                    <span className={`diag-kv__value ${combat === 'On' ? 'is-on' : ''}`}>
                        {combat || '—'}
                    </span>
                </div>
                {budget.length ? (
                    <div className="diag-budget">
                        <div className="diag-budget__label">Budget</div>
                        <div className="diag-budget__grid">
                            {budget.map((row) => (
                                <div key={row.key} className="diag-budget__cell">
                                    <span className="diag-budget__name">{row.label}</span>
                                    <span className="diag-budget__num">{formatBudgetNum(row.value)}</span>
                                </div>
                            ))}
                        </div>
                    </div>
                ) : null}
                {diagnostics.waterfall_error ? (
                    <div className="diag-summary__warn">{String(diagnostics.waterfall_error)}</div>
                ) : null}
            </section>

            {Array.isArray(diagnostics.llm_routes) && diagnostics.llm_routes.length ? (
                <section className="analyst-section">
                    <header className="analyst-header">
                        <span className="analyst-title">Routes</span>
                    </header>
                    <ul className="diag-extraction-list">
                        {diagnostics.llm_routes.map((row, idx) => {
                            const who = row.model ? `${row.provider}/${row.model}` : (row.provider || '—');
                            const hops = [];
                            if (row.fallback_used) hops.push('fallback');
                            const skipped = Array.isArray(row.skipped) ? row.skipped.filter(Boolean) : [];
                            const failed = Array.isArray(row.failed) ? row.failed.filter(Boolean) : [];
                            if (skipped.length) hops.push(`skipped ${skipped.join(', ')}`);
                            if (failed.length) hops.push(`failed ${failed.join(', ')}`);
                            const extra = hops.length ? ` (${hops.join('; ')})` : '';
                            return (
                                <li key={`${row.stage}-${idx}`} className="diag-extraction-row">
                                    <span className="diag-extraction-text">
                                        {row.stage || 'llm'}: {who}{extra}
                                    </span>
                                </li>
                            );
                        })}
                    </ul>
                </section>
            ) : null}

            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">State updates</span>
                    {analystPending ? (
                        <span className="analyst-status status-skip">Background…</span>
                    ) : null}
                    {pipeline?.validate_retry?.attempted ? (
                        <span className="analyst-status status-skip">Validate retry</span>
                    ) : null}
                </header>
                {combatFromUpdates.length === 0 && stateUpdates.length === 0 ? (
                    <div className="analyst-muted">
                        {analystPending ? 'Analyst running in background…' : 'No state changes.'}
                    </div>
                ) : (
                    <ul className="diag-extraction-list">
                        {combatFromUpdates.map((ext, idx) => (
                            <li key={`combat-${idx}`} className="diag-extraction-row">
                                <span className="diag-extraction-text">{formatExtractionLine(ext)}</span>
                            </li>
                        ))}
                        {stateUpdates.map((ext, idx) => {
                            const key = `${idx}`;
                            const revertedRow = reverted[key];
                            const canRevert = ext.committed && !revertedRow
                                && (ext.type === 'relation' || ext.type === 'attribute');
                            return (
                                <li
                                    key={key}
                                    className={`diag-extraction-row ${revertedRow ? 'reverted' : ''}`}
                                >
                                    <span className="diag-extraction-text">{formatExtractionLine(ext)}</span>
                                    {ext.flag && !isInternalFlag(ext.flag) ? (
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

            <PulledContextPanel
                diagnostics={diagnostics}
                characters={characters}
                worldName={worldName}
                onOpenStudioCharacter={onOpenStudioCharacter}
                showVitals={showVitals}
            />

            {agendas.length > 0 ? (
                <section className="analyst-section">
                    <header className="analyst-header">
                        <span className="analyst-title">Agendas</span>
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

            {(rawDump.trim() || promptBlocks.length > 0) ? (
                <details className="diag-details">
                    <summary>Developer details</summary>
                    {rawDump.trim() ? (
                        <details className="diag-details">
                            <summary>Raw model output</summary>
                            <pre className="raw-model-output__body raw-model-output__body--wing">{rawDump}</pre>
                        </details>
                    ) : null}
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
                </details>
            ) : null}
        </div>
    );
}
