export default function AnalystLogs({ diagnostics }) {
    if (!diagnostics) return <div className="analyst-logs-empty">No active diagnostics.</div>;

    const pipeline = diagnostics.analyst_pipeline || {};
    const agendas = diagnostics.agenda_tick || [];

    const renderExtraction = (ext, idx) => {
        const isRelation = ext.type === 'relation';
        
        return (
            <div key={idx} className={`extraction-card ${ext.committed ? 'committed' : 'flagged'} ${isRelation ? 'relation' : 'attribute'}`}>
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
                </div>
            </div>
        );
    };

    return (
        <div className="analyst-logs">
            <section className="analyst-section">
                <header className="analyst-header">
                    <div className="analyst-header-left">
                        <span className="analyst-title">ANALYST PIPELINE</span>
                        <div className="analyst-badge">DETERMINISTIC V2</div>
                    </div>
                    <span className={`analyst-status ${pipeline.status === 'completed' ? 'status-ok' : 'status-skip'}`}>
                        {pipeline.status || 'SKIPPED'}
                    </span>
                </header>
                
                {pipeline.classification && (
                    <div className="analyst-classification">
                        <div className="class-node">
                            <span className="class-label">RELEVANCE</span>
                            <span className={`class-value ${pipeline.classification.state_relevant ? 'yes' : 'no'}`}>
                                {pipeline.classification.state_relevant ? 'RELEVANT' : 'FLAVOR'}
                            </span>
                        </div>
                        <div className="class-node">
                            <span className="class-label">CATEGORIES</span>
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
                    <span className="analyst-title">NPC AGENDAS</span>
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
                                    {ag.resolved && <span className="agenda-resolved">GOAL REACHED</span>}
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
        </div>
    );
}
