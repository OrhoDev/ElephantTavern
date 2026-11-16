import { useEffect, useState } from 'react';
import { collectRawModelOutput } from '../../utils/dialoguePlaceholders';
import { API_BASE } from '../../utils/apiBase';
import PulledContextPanel from './PulledContextPanel';
import { shouldShowCombatVitals } from '../../utils/combatVitals';
import { formatProofExtraction } from './turnProofCopy';
import { isDeferredAnalystDiagnostics } from '../../utils/analystPending';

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
    return formatProofExtraction(ext) || JSON.stringify(ext);
}

function archiveLine(item) {
    const text = formatProofExtraction(item?.payload || {});
    if (text) return text;
    const kind = String(item?.type || 'note').replace(/_/g, ' ');
    return kind;
}

function ArchiveSection({ groups, busy, onDecide }) {
    if (!groups.length) return null;
    return (
        <section className="analyst-section">
            <header className="analyst-header">
                <span className="analyst-title">Archive</span>
            </header>
            {groups.map((group) => (
                <div key={group.turn}>
                    <div className="diag-budget__label">Turn {group.turn}</div>
                    <ul className="diag-extraction-list">
                        {group.items.map((item) => {
                            const key = `${item.source_session_id}:${item.source_turn}:${item.ordinal}`;
                            const rowBusy = !!busy[key];
                            return (
                                <li key={key} className="diag-extraction-row">
                                    <span className="diag-extraction-text">{archiveLine(item)}</span>
                                    {item.keepable ? (
                                        <>
                                            <button
                                                type="button"
                                                className="ext-revert-btn"
                                                onClick={() => onDecide(item, 'keep')}
                                                disabled={rowBusy}
                                            >
                                                {rowBusy ? '…' : 'Keep'}
                                            </button>
                                            <button
                                                type="button"
                                                className="ext-revert-btn"
                                                onClick={() => onDecide(item, 'dismiss')}
                                                disabled={rowBusy}
                                            >
                                                Dismiss
                                            </button>
                                        </>
                                    ) : null}
                                </li>
                            );
                        })}
                    </ul>
                </div>
            ))}
        </section>
    );
}

function groupArchive(items) {
    const groups = [];
    const byTurn = new Map();
    for (const item of items) {
        const turn = Number(item.source_turn);
        if (!byTurn.has(turn)) {
            const group = { turn, items: [] };
            byTurn.set(turn, group);
            groups.push(group);
        }
        byTurn.get(turn).items.push(item);
    }
    return groups;
}

function BudgetBar({ waterfall }) {
    const cap = Number(waterfall?.total_cap);
    const memory = Number(waterfall?.memory_budget);
    const lore = Number(waterfall?.nce_budget);
    if (!Number.isFinite(cap) || cap <= 0) return null;
    const memPct = Number.isFinite(memory) ? Math.max(0, Math.min(100, (memory / cap) * 100)) : 0;
    const lorePct = Number.isFinite(lore) ? Math.max(0, Math.min(100 - memPct, (lore / cap) * 100)) : 0;
    return (
        <div className="diag-budget-bar" aria-hidden>
            <span className="diag-budget-bar__mem" style={{ width: `${memPct}%` }} />
            <span className="diag-budget-bar__lore" style={{ width: `${lorePct}%` }} />
        </div>
    );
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
    pending = false,
}) {
    const [reverted, setReverted] = useState({});
    const [reverting, setReverting] = useState({});
    const [archive, setArchive] = useState([]);
    const [archiveBusy, setArchiveBusy] = useState({});

    const loadArchive = async () => {
        try {
            const res = await fetch(`${API_BASE}/api/memory/analyst/archive`);
            if (!res.ok) return;
            const data = await res.json();
            setArchive(Array.isArray(data.items) ? data.items : []);
        } catch {
            /* ignore */
        }
    };

    useEffect(() => {
        loadArchive();
    }, [diagnostics, pending]);

    const decideArchive = async (item, action) => {
        const key = `${item.source_session_id}:${item.source_turn}:${item.ordinal}`;
        setArchiveBusy((r) => ({ ...r, [key]: true }));
        try {
            const res = await fetch(`${API_BASE}/api/memory/analyst/archive/${action}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    source_session_id: item.source_session_id,
                    source_turn: item.source_turn,
                    ordinal: item.ordinal,
                }),
            });
            if (res.ok) await loadArchive();
        } catch {
            /* ignore */
        }
        setArchiveBusy((r) => ({ ...r, [key]: false }));
    };

    const archiveGroups = groupArchive(archive);

    if (!diagnostics) {
        return (
            <div className="analyst-logs analyst-logs--simple">
                <ArchiveSection groups={archiveGroups} busy={archiveBusy} onDecide={decideArchive} />
                {archiveGroups.length ? null : (
                    <div className="analyst-logs-empty">No diagnostics for this turn yet.</div>
                )}
            </div>
        );
    }

    const pipeline = diagnostics.analyst_pipeline || {};
    const extractions = Array.isArray(pipeline.extractions) ? pipeline.extractions : [];
    const combat = resolveCombat(diagnostics, extractions);
    const budget = budgetRows(diagnostics.waterfall);
    const rawDump = collectRawModelOutput(diagnostics);
    const promptBlocks = diagnostics.prompt_blocks && typeof diagnostics.prompt_blocks === 'object'
        ? Object.entries(diagnostics.prompt_blocks).filter(([, v]) => v != null && String(v).trim())
        : [];
    const analystPending = pending || isDeferredAnalystDiagnostics(diagnostics);
    const showVitals = shouldShowCombatVitals(diagnostics);

    const stateUpdates = extractions.filter((ext) => ext?.type !== 'combat_state');
    const combatFromUpdates = extractions.filter((ext) => ext?.type === 'combat_state');

    const handleRevert = async (ext, idx) => {
        const key = `${idx}`;
        setReverting((r) => ({ ...r, [key]: true }));
        try {
            let body;
            if (ext.type === 'relation') {
                body = {
                    entity_name: ext.subject,
                    predicate: ext.predicate,
                    object_name: ext.object,
                    extract_type: 'relation',
                };
            } else if (ext.type === 'secret_discover' || ext.type === 'secret') {
                body = {
                    entity_name: ext.entity || ext.audience || '',
                    secret_id: ext.secret_id || ext.id || ext.attribute,
                    extract_type: 'secret',
                };
            } else if (ext.type === 'itinerary') {
                body = {
                    extract_type: 'itinerary',
                    stop_id: ext.stop_id || ext.id || '',
                };
            } else {
                body = {
                    entity_name: ext.entity,
                    attribute: ext.attribute,
                    extract_type: ext.type || 'attribute',
                };
            }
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
            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">What changed</span>
                    {analystPending ? (
                        <span className="analyst-status status-skip">Still catching up…</span>
                    ) : null}
                    {pipeline?.validate_retry?.attempted ? (
                        <span className="analyst-status status-skip">Checked again</span>
                    ) : null}
                </header>
                {combatFromUpdates.length === 0 && stateUpdates.length === 0 ? (
                    <div className="analyst-muted">
                        {analystPending ? 'The engine is still writing down what happened…' : 'Nothing in the database changed this turn.'}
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
                                && (
                                    ext.type === 'relation'
                                    || ext.type === 'attribute'
                                    || ext.type === 'secret_discover'
                                    || ext.type === 'secret'
                                    || ext.type === 'itinerary'
                                );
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

            <ArchiveSection groups={archiveGroups} busy={archiveBusy} onDecide={decideArchive} />

            <PulledContextPanel
                diagnostics={diagnostics}
                characters={characters}
                worldName={worldName}
                onOpenStudioCharacter={onOpenStudioCharacter}
                showVitals={showVitals}
            />

            <section className="diag-status-strip">
                <div className="diag-kv">
                    <span className="diag-kv__label">Fighting</span>
                    <span className={`diag-kv__value ${combat === 'On' ? 'is-on' : ''}`}>
                        {combat === 'On' ? 'Yes' : combat === 'Off' ? 'No' : '—'}
                    </span>
                </div>
                {budget.length ? (
                    <div className="diag-budget">
                        <div className="diag-budget__label">How much of the prompt</div>
                        <BudgetBar waterfall={diagnostics.waterfall} />
                        <div className="diag-budget__grid">
                            {budget.map((row) => (
                                <div key={row.key} className="diag-budget__cell">
                                    <span className="diag-budget__name">
                                        {row.key === 'nce' ? 'Lore' : row.key === 'tech' ? 'Moves' : row.label}
                                    </span>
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
                        <span className="analyst-title">Models used</span>
                    </header>
                    <ul className="diag-extraction-list">
                        {diagnostics.llm_routes.map((row, idx) => {
                            const who = row.model ? `${row.provider}/${row.model}` : (row.provider || '—');
                            const hops = [];
                            if (row.fallback_used) hops.push('used a backup');
                            const skipped = Array.isArray(row.skipped) ? row.skipped.filter(Boolean) : [];
                            const failed = Array.isArray(row.failed) ? row.failed.filter(Boolean) : [];
                            if (skipped.length) hops.push(`skipped ${skipped.join(', ')}`);
                            if (failed.length) hops.push(`failed ${failed.join(', ')}`);
                            const extra = hops.length ? ` (${hops.join('; ')})` : '';
                            return (
                                <li key={`${row.stage}-${idx}`} className="diag-extraction-row">
                                    <span className="diag-extraction-text">
                                        {row.stage || 'llm'}: {who}
                                        {row.structured_output ? ` · ${row.structured_output}` : ''}
                                        {row.schema_dropped ? ' · schema dropped' : ''}
                                        {extra}
                                    </span>
                                </li>
                            );
                        })}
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
