import { useState } from 'react';

export default function AnalystLogs({ diagnostics }) {
    if (!diagnostics) return <div className="analyst-logs-empty">No active diagnostics.</div>;

    const pipeline = diagnostics.analyst_pipeline || {};
    const agendas = diagnostics.agenda_tick || [];
    const llmStages = Array.isArray(diagnostics.llm_raw_responses) ? diagnostics.llm_raw_responses : [];
    const fallbackStages = [
        diagnostics.npc_decisions_raw
            ? { stage: 'intent', content: diagnostics.npc_decisions_raw, skipped: false }
            : null,
        diagnostics.validation_raw_response
            ? { stage: 'referee', content: diagnostics.validation_raw_response, skipped: false }
            : null,
        diagnostics.raw_response
            ? { stage: 'narrator', content: diagnostics.raw_response, skipped: false }
            : null,
    ].filter(Boolean);
    const stageRows = llmStages.length ? llmStages : fallbackStages;
    const [reverted, setReverted] = useState({});
    const [reverting, setReverting] = useState({});

    const handleRevert = async (ext, idx) => {
        const key = `${idx}`;
        setReverting(r => ({ ...r, [key]: true }));
        try {
            const body = ext.type === 'relation'
                ? { entity_name: ext.subject, predicate: ext.predicate, object_name: ext.object }
                : { entity_name: ext.entity, attribute: ext.attribute };
            const res = await fetch('/api/memory/analyst/revert', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            const data = await res.json();
            if (res.ok && data.status === 'reverted') {
                setReverted(r => ({ ...r, [key]: true }));
            }
        } catch {}
        setReverting(r => ({ ...r, [key]: false }));
    };

    const renderExtraction = (ext, idx) => {
        const isRelation = ext.type === 'relation';
        const key = `${idx}`;
        const isReverted = reverted[key];
        const isReverting = reverting[key];
        
        return (
            <div key={idx} className={`extraction-card ${isReverted ? 'reverted' : ext.committed ? 'committed' : 'flagged'} ${isRelation ? 'relation' : 'attribute'}`}>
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
            <section className="analyst-section">
                <header className="analyst-header">
                    <div className="analyst-header-left">
                        <span className="analyst-title">Analyst pipeline</span>
                        <div className="analyst-badge">DETERMINISTIC V2</div>
                    </div>
                    <span className={`analyst-status ${pipeline.status === 'completed' ? 'status-ok' : 'status-skip'}`}>
                        {pipeline.status || 'SKIPPED'}
                    </span>
                </header>
                
                {pipeline.classification && (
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
                                {(pipeline.classification.categories || []).join(' · ')}
                            </span>
                        </div>
                    </div>
                )}

                <div className="analyst-extractions">
                    {pipeline.extractions && pipeline.extractions.length > 0 ? (
                        pipeline.extractions.map(renderExtraction)
                    ) : (
                        <div className="analyst-muted">No state extractions this turn.</div>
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
                                {ag.offscreen_event && (
                                    <div className="agenda-offscreen">
                                        <span className="offscreen-label">WORLD EVENT:</span>
                                        <span className="offscreen-text">{ag.offscreen_event}</span>
                                    </div>
                                )}
                            </div>
                        ))
                    ) : (
                        <div className="analyst-muted">No active NPC plans in this region.</div>
                    )}
                </div>
            </section>

            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">Raw AI responses</span>
                </header>
                {stageRows.length === 0 ? (
                    <div className="analyst-muted">No raw model payloads captured for this turn.</div>
                ) : (
                    <div className="agenda-list">
                        {stageRows.map((row, idx) => {
                            const stage = String(row?.stage || `stage_${idx}`);
                            const skipped = !!row?.skipped;
                            const status = String(row?.status || '').trim();
                            const reason = String(row?.reason || '').trim();
                            const content = String(row?.content || '').trim();
                            const promptTok = Number(row?.prompt_tokens || 0);
                            const completionTok = Number(row?.completion_tokens || 0);
                            return (
                                <details key={`${stage}-${idx}`} className="agenda-card">
                                    <summary className="agenda-main" style={{ cursor: 'pointer' }}>
                                        <span className="agenda-entity">{stage}</span>
                                        <span className="agenda-goal">
                                            {skipped
                                                ? `skipped${reason ? ` - ${reason}` : ''}`
                                                : `${status || 'ok'} - ${promptTok}P/${completionTok}C`}
                                        </span>
                                    </summary>
                                    <div className="agenda-offscreen" style={{ marginTop: 8 }}>
                                        <pre
                                            className="offscreen-text"
                                            style={{
                                                whiteSpace: 'pre-wrap',
                                                maxHeight: 320,
                                                overflow: 'auto',
                                                margin: 0,
                                            }}
                                        >
                                            {content || (skipped ? '(stage skipped)' : '(empty response)')}
                                        </pre>
                                    </div>
                                </details>
                            );
                        })}
                    </div>
                )}
            </section>
        </div>
    );
}
