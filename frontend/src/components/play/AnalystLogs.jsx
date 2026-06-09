import { useState } from 'react';
import { collectRawModelOutput } from '../../utils/dialoguePlaceholders';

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
};

export default function AnalystLogs({ diagnostics }) {
    if (!diagnostics) return <div className="analyst-logs-empty">No active diagnostics.</div>;

    const pipeline = diagnostics.analyst_pipeline || {};
    const agendas = diagnostics.agenda_tick || [];
    const fullRawDump = collectRawModelOutput(diagnostics);
    const promptBlocks = diagnostics.prompt_blocks && typeof diagnostics.prompt_blocks === 'object'
        ? Object.entries(diagnostics.prompt_blocks).filter(([, v]) => v != null && String(v).trim())
        : [];

    const [reverted, setReverted] = useState({});
    const [reverting, setReverting] = useState({});

    const handleRevert = async (ext, idx) => {
        const key = `${idx}`;
        setReverting((r) => ({ ...r, [key]: true }));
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
            <section className="analyst-section">
                <header className="analyst-header">
                    <span className="analyst-title">Raw model output</span>
                </header>
                {!fullRawDump.trim() ? (
                    <div className="analyst-muted">No raw model payloads captured for this turn.</div>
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
                                {(pipeline.classification.categories || []).join(' · ')}
                            </span>
                        </div>
                    </div>
                ) : null}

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
                                {ag.offscreen_event ? (
                                    <div className="agenda-offscreen">
                                        <span className="offscreen-label">WORLD EVENT:</span>
                                        <span className="offscreen-text">{ag.offscreen_event}</span>
                                    </div>
                                ) : null}
                            </div>
                        ))
                    ) : (
                        <div className="analyst-muted">No active NPC plans in this region.</div>
                    )}
                </div>
            </section>
        </div>
    );
}
