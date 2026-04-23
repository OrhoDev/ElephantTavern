import React from 'react';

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

            <style jsx>{`
                .analyst-logs {
                    display: flex;
                    flex-direction: column;
                    gap: 2rem;
                    padding: 1.25rem;
                    font-family: 'Inter', sans-serif;
                    font-size: 0.75rem;
                    color: #cbd5e1;
                    background: rgba(15, 23, 42, 0.6);
                    backdrop-filter: blur(12px);
                    border: 1px solid rgba(255, 255, 255, 0.05);
                }
                .analyst-section {
                    display: flex;
                    flex-direction: column;
                    gap: 1rem;
                }
                .analyst-header {
                    display: flex;
                    justify-content: space-between;
                    align-items: center;
                    border-bottom: 1px solid rgba(255, 255, 255, 0.1);
                    padding-bottom: 0.5rem;
                }
                .analyst-header-left {
                    display: flex;
                    align-items: center;
                    gap: 0.75rem;
                }
                .analyst-title {
                    font-size: 0.7rem;
                    font-weight: 800;
                    letter-spacing: 0.15em;
                    color: #94a3b8;
                }
                .analyst-badge {
                    background: rgba(56, 189, 248, 0.1);
                    color: #38bdf8;
                    font-size: 0.6rem;
                    padding: 0.1rem 0.4rem;
                    border-radius: 2px;
                    border: 1px solid rgba(56, 189, 248, 0.2);
                }
                .analyst-status {
                    font-size: 0.6rem;
                    font-weight: bold;
                    letter-spacing: 0.05em;
                }
                .status-ok { color: #4ade80; }
                .status-skip { color: #64748b; }
                
                .analyst-classification {
                    display: flex;
                    flex-direction: column;
                    gap: 0.5rem;
                    padding: 0.75rem;
                    background: rgba(255, 255, 255, 0.02);
                    border: 1px solid rgba(255, 255, 255, 0.05);
                }
                .class-node {
                    display: flex;
                    justify-content: space-between;
                }
                .class-label { color: #64748b; font-size: 0.6rem; font-weight: bold; }
                .class-value { color: #f8fafc; }
                .class-value.yes { color: #38bdf8; }
                .class-value.no { color: #64748b; }

                .analyst-extractions {
                    display: flex;
                    flex-direction: column;
                    gap: 0.75rem;
                }
                .extraction-card {
                    padding: 0.75rem;
                    background: rgba(255, 255, 255, 0.03);
                    border-radius: 4px;
                    border: 1px solid rgba(255, 255, 255, 0.05);
                    transition: transform 0.2s ease;
                }
                .extraction-card:hover {
                    background: rgba(255, 255, 255, 0.05);
                    transform: translateX(2px);
                }
                .extraction-card.committed { border-left: 3px solid #10b981; }
                .extraction-card.flagged { border-left: 3px solid #ef4444; }
                
                .extraction-main {
                    display: flex;
                    gap: 0.5rem;
                    align-items: center;
                    margin-bottom: 0.4rem;
                    flex-wrap: wrap;
                }
                .ext-entity, .ext-subject { font-weight: bold; color: #38bdf8; }
                .ext-predicate { color: #94a3b8; font-style: italic; }
                .ext-object { font-weight: bold; color: #f472b6; }
                .ext-attr { color: #94a3b8; }
                .ext-arrow { color: #475569; }
                .ext-val { color: #f8fafc; font-weight: 500; }
                
                .ext-valence { font-size: 0.65rem; font-weight: 900; margin-left: auto; }
                .ext-valence.positive { color: #4ade80; }
                .ext-valence.negative { color: #f87171; }

                .extraction-meta {
                    display: flex;
                    flex-direction: column;
                    gap: 0.25rem;
                    font-size: 0.6rem;
                    color: #64748b;
                }
                .status-CLEAN { color: #4ade80; }
                .status-CONTRADICTION { color: #f87171; }
                .status-AMBIGUOUS { color: #fbbf24; }
                .ext-flag { color: #fbbf24; font-weight: bold; }
                .ext-memo { color: #94a3b8; font-style: italic; margin-top: 0.2rem; }

                .agenda-list {
                    display: flex;
                    flex-direction: column;
                    gap: 1rem;
                }
                .agenda-card {
                    padding: 0.75rem;
                    background: rgba(255, 255, 255, 0.02);
                    border: 1px solid rgba(255, 255, 255, 0.05);
                    border-radius: 4px;
                }
                .agenda-main {
                    display: flex;
                    flex-direction: column;
                    margin-bottom: 0.75rem;
                }
                .agenda-entity { font-weight: bold; color: #38bdf8; font-size: 0.6rem; letter-spacing: 0.05em; }
                .agenda-goal { color: #f8fafc; font-size: 0.75rem; margin-top: 0.2rem; }
                
                .agenda-progress-row {
                    display: flex;
                    align-items: center;
                    gap: 1rem;
                }
                .agenda-bar-bg {
                    flex: 1;
                    height: 6px;
                    background: #1e293b;
                    border-radius: 3px;
                    overflow: hidden;
                }
                .agenda-bar-fill {
                    height: 100%;
                    background: linear-gradient(90deg, #0ea5e9, #38bdf8);
                    transition: width 0.8s cubic-bezier(0.4, 0, 0.2, 1);
                }
                .agenda-percent { width: 2.5rem; text-align: right; font-size: 0.65rem; color: #94a3b8; }
                .agenda-resolved { color: #10b981; font-weight: bold; font-size: 0.6rem; }
                
                .agenda-offscreen {
                    margin-top: 0.75rem;
                    padding: 0.5rem;
                    background: rgba(244, 63, 94, 0.05);
                    border: 1px dashed rgba(244, 63, 94, 0.2);
                    border-radius: 4px;
                }
                .offscreen-label { color: #f43f5e; font-weight: bold; margin-right: 0.4rem; font-size: 0.6rem; }
                .offscreen-text { color: #fda4af; font-style: italic; }
                
                .analyst-muted { color: #475569; font-style: italic; padding: 0.5rem; }
                .analyst-logs-empty { color: #475569; font-style: italic; padding: 1rem; }
            `}</style>
        </div>
    );
}
