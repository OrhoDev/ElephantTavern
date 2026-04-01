import { useState, useMemo } from 'react';

export default function HistoryPanel({ isOpen, onClose, turnLog, eventLog, onExport, onNewSimulation, onSyncProgression, debugOpen, setDebugOpen, diagnostics }) {
    const [query, setQuery] = useState('');
    const [activeTab, setActiveTab] = useState('dialogue'); // 'dialogue' | 'events' | 'techniques'
    const diag = diagnostics || {};

    // ══ DIALOGUE SEARCH ══
    const dialogueResults = useMemo(() => {
        if (!turnLog?.length) return [];
        if (!query.trim()) return turnLog;

        const lower = query.toLowerCase();
        return turnLog.filter(entry => {
            if (entry.user_input?.toLowerCase().includes(lower)) return true;
            if (entry.scene?.toLowerCase().includes(lower)) return true;
            if (entry.panels?.some(p => {
                if (p.text?.toLowerCase().includes(lower)) return true;
                if (p.speaker?.toLowerCase().includes(lower)) return true;
                return false;
            })) return true;
            return false;
        });
    }, [query, turnLog]);

    // ══ EVENT LOG (PROGRESSION) ══
    const filteredEvents = useMemo(() => {
        if (!eventLog?.length) return [];
        if (!query.trim()) return eventLog;
        const lower = query.toLowerCase();
        return eventLog.filter(e => 
            e.detail?.toLowerCase().includes(lower) ||
            e.type?.toLowerCase().includes(lower) ||
            e.character?.toLowerCase().includes(lower)
        );
    }, [query, eventLog]);

    // ══ TECHNIQUE USAGE STATS ══
    const techniqueStats = useMemo(() => {
        if (!eventLog?.length) return [];
        const counts = {};
        for (const evt of eventLog) {
            if (evt.type === 'technique_used') {
                const key = `${evt.character}: ${evt.detail}`;
                counts[key] = (counts[key] || 0) + 1;
            }
        }
        return Object.entries(counts)
            .map(([name, count]) => ({ name, count }))
            .sort((a, b) => b.count - a.count);
    }, [eventLog]);

    const highlightMatch = (text, q) => {
        if (!q || !text) return text;
        const lower = q.toLowerCase();
        const idx = text.toLowerCase().indexOf(lower);
        if (idx === -1) return text;
        return (
            <>
                {text.substring(0, idx)}
                <mark style={{ background: '#ff0', color: '#000', padding: '0 1px' }}>{text.substring(idx, idx + q.length)}</mark>
                {text.substring(idx + q.length)}
            </>
        );
    };

    const getSnippet = (entry) => {
        const lower = query.toLowerCase();
        if (entry.user_input?.toLowerCase().includes(lower)) {
            return { type: 'action', text: entry.user_input };
        }
        for (const p of (entry.panels || [])) {
            if (p.text?.toLowerCase().includes(lower)) {
                return { type: p.type, speaker: p.speaker, text: p.text.substring(0, 120) + (p.text.length > 120 ? '...' : '') };
            }
            if (p.speaker?.toLowerCase().includes(lower)) {
                return { type: p.type, speaker: p.speaker, text: p.text?.substring(0, 80) || '' };
            }
        }
        const narr = entry.panels?.find(p => p.type === 'narration' || p.type === 'dialogue');
        return narr ? { type: narr.type, speaker: narr.speaker, text: narr.text?.substring(0, 100) || '' } : { type: 'action', text: entry.user_input || '' };
    };

    const eventTypeLabel = (type) => {
        switch (type) {
            case 'technique_used': return '⚡';
            case 'combat_impact': return '💥';
            case 'spawn': return '🔮';
            default: return '📝';
        }
    };

    return (
        <div className={`right-panel ${isOpen ? 'open' : ''}`}>
            {/* The outer handle button is removed, closing is now internal */}
            <div className="rp-inner">
                <div className="rp-header">
                    <span className="rp-title">Session Log</span>
                </div>

                {/* Vertical Control Center (Moved from HUD) */}
                <div className="hp-controls">
                    <button className="btn-knt hp-ctrl-btn" onClick={onExport} title="Export Session Data">EXPORT</button>
                    <button className="btn-knt hp-ctrl-btn" onClick={onSyncProgression} title="Sync Character Progression">SYNC PROG</button>
                    <button className="btn-knt hp-ctrl-btn" onClick={onNewSimulation} style={{ background: '#300' }} title="Return to Setup">NEW SIM</button>
                    <button className="btn-knt hp-ctrl-btn" onClick={() => setDebugOpen(!debugOpen)} title="Toggle diagnostics">
                        {debugOpen ? 'HIDE DIAG' : 'SHOW DIAG'}
                    </button>
                </div>

                {debugOpen && (
                    <div style={{ border: '1px solid #222', margin: '0.6rem 0.8rem', padding: '0.6rem', background: '#090909', color: '#c9c9c9', fontFamily: 'monospace', fontSize: '0.62rem' }}>
                        <div style={{ color: '#8fd3ff', marginBottom: '0.4rem' }}>
                            prompt: {diag?.token_totals_this_turn?.prompt ?? '-'} | completion: {diag?.token_totals_this_turn?.completion ?? '-'} | tier: {diag?.tier ?? '-'}
                        </div>
                        <div style={{ color: '#9fe6a0', marginBottom: '0.45rem' }}>
                            retrieval: {diag?.retrieval?.path || '-'} | mode: {diag?.retrieval?.mode || '-'} | selected: {diag?.retrieval?.selected_count ?? '-'} | embed_ok: {String(diag?.retrieval?.query_embedding_ok ?? '-')} | perm_inj: {String(diag?.retrieval?.permission_fallback_inject ?? '-')} | fallback: {String(diag?.retrieval?.fallback_used ?? '-')}
                        </div>
                        <div style={{ color: '#e6c98f', marginBottom: '0.45rem' }}>
                            dialogue bank: selected {diag?.dialogue_bank?.selected_count ?? '-'} | loaded {diag?.dialogue_bank?.entries_loaded ?? '-'} | errors {diag?.dialogue_bank?.validation_errors?.length ?? 0}
                        </div>
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.35rem', marginBottom: '0.45rem' }}>
                            <div style={{ border: '1px solid #222', padding: '0.35rem' }}>
                                <div style={{ color: '#7f7f7f' }}>Turn Tokens (Total)</div>
                                <div style={{ color: '#e7e7e7' }}>
                                    {(Number(diag?.token_totals_this_turn?.prompt || 0) + Number(diag?.token_totals_this_turn?.completion || 0)) || 0}
                                </div>
                            </div>
                            <div style={{ border: '1px solid #222', padding: '0.35rem' }}>
                                <div style={{ color: '#7f7f7f' }}>Session Tokens (Total)</div>
                                <div style={{ color: '#e7e7e7' }}>
                                    {(Number(diag?.token_totals_session?.prompt || 0) + Number(diag?.token_totals_session?.completion || 0)) || 0}
                                </div>
                            </div>
                            <div style={{ border: '1px solid #222', padding: '0.35rem' }}>
                                <div style={{ color: '#7f7f7f' }}>Verdict</div>
                                <div style={{ color: '#e7e7e7' }}>{diag?.validation_verdict || '-'}</div>
                            </div>
                            <div style={{ border: '1px solid #222', padding: '0.35rem' }}>
                                <div style={{ color: '#7f7f7f' }}>Turn</div>
                                <div style={{ color: '#e7e7e7' }}>{diag?.turn_count_before ?? '-'} {'->'} {diag?.turn_count_after ?? '-'}</div>
                            </div>
                            <div style={{ border: '1px solid #222', padding: '0.35rem' }}>
                                <div style={{ color: '#7f7f7f' }}>History lines loaded</div>
                                <div style={{ color: '#e7e7e7' }}>{(diag?.prompt_blocks?.history || '').split('\n').filter(Boolean).length || 0}</div>
                            </div>
                            <div style={{ border: '1px solid #222', padding: '0.35rem' }}>
                                <div style={{ color: '#7f7f7f' }}>Entities loaded</div>
                                <div style={{ color: '#e7e7e7' }}>{(diag?.prompt_blocks?.active_entities || '').split('## ').length - 1 || 0}</div>
                            </div>
                        </div>
                        <div style={{ marginBottom: '0.45rem', color: '#9a9a9a', lineHeight: 1.4 }}>
                            Read order: <b>tier</b> (social/combat profile) {'->'} <b>validation_verdict</b> (rule pass/fail) {'->'} <b>prompt_blocks</b> (exact memory slices loaded) {'->'} <b>npc_decisions_parsed</b> (decision engine output) {'->'} <b>raw_response</b> (model final output) {'->'} <b>token_totals_this_turn</b> (cost).
                        </div>
                        <details style={{ marginBottom: '0.4rem' }}>
                            <summary style={{ cursor: 'pointer', color: '#b3b3b3' }}>Memory slices quick view</summary>
                            <div style={{ marginTop: '0.35rem', color: '#9a9a9a' }}>
                                logic_constraints: {(diag?.prompt_blocks?.logic_constraints || '').slice(0, 180) || '[empty]'}...
                                <br />
                                current_state: {(diag?.prompt_blocks?.current_state || '').slice(0, 180) || '[empty]'}...
                                <br />
                                user_action: {(diag?.prompt_blocks?.user_action || '').slice(0, 180) || '[empty]'}...
                            </div>
                        </details>
                        <pre style={{ margin: 0, maxHeight: '18rem', overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                            {JSON.stringify(diag, null, 2)}
                        </pre>
                    </div>
                )}

                {/* Tab Bar */}
                <div className="hp-tabs">
                    <button 
                        className={`hp-tab ${activeTab === 'dialogue' ? 'active' : ''}`}
                        onClick={() => setActiveTab('dialogue')}
                    >
                        Log
                    </button>
                    <button 
                        className={`hp-tab ${activeTab === 'events' ? 'active' : ''}`}
                        onClick={() => setActiveTab('events')}
                    >
                        Events
                    </button>
                    <button 
                        className={`hp-tab ${activeTab === 'techniques' ? 'active' : ''}`}
                        onClick={() => setActiveTab('techniques')}
                    >
                        Techniques
                    </button>
                </div>

                <div className="hp-search-wrap">
                    <input
                        className="hp-search"
                        value={query}
                        onChange={e => setQuery(e.target.value)}
                        placeholder={
                            activeTab === 'dialogue' ? 'Search dialogue, actions...' :
                            activeTab === 'events' ? 'Search events...' :
                            'Filter techniques...'
                        }
                    />
                </div>

                <div className="hp-results">
                    {/* ══ DIALOGUE TAB ══ */}
                    {activeTab === 'dialogue' && (
                        <>
                            {dialogueResults.length === 0 && (
                                <div className="hp-empty">
                                    {query ? 'No results found.' : 'No turns recorded yet.'}
                                </div>
                            )}
                            {dialogueResults.map((entry, i) => {
                                const snippet = getSnippet(entry);
                                return (
                                    <div key={i} className="hp-result">
                                        <div className="hp-result-header">
                                            <span className="hp-turn-num">T{entry.turn}</span>
                                            <span className="hp-scene">{entry.scene}</span>
                                        </div>
                                        <div className="hp-action">
                                            <span className="hp-action-label">→</span>
                                            <span>{highlightMatch(entry.user_input, query)}</span>
                                        </div>
                                        {snippet.speaker && (
                                            <div className="hp-snippet">
                                                <span className="hp-snippet-speaker">{highlightMatch(snippet.speaker, query)}:</span>
                                                <span className="hp-snippet-text"> "{highlightMatch(snippet.text, query)}"</span>
                                            </div>
                                        )}
                                        {!snippet.speaker && snippet.type !== 'action' && (
                                            <div className="hp-snippet">
                                                <span className="hp-snippet-text">{highlightMatch(snippet.text, query)}</span>
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
                        </>
                    )}

                    {/* ══ EVENTS TAB ══ */}
                    {activeTab === 'events' && (
                        <>
                            {filteredEvents.length === 0 && (
                                <div className="hp-empty">
                                    {query ? 'No matching events.' : 'No events recorded yet.'}
                                </div>
                            )}
                            {filteredEvents.map((evt, i) => (
                                <div key={i} className="hp-result hp-event-entry">
                                    <div className="hp-result-header">
                                        <span className="hp-turn-num">T{evt.turn}</span>
                                        <span className="hp-event-type">{eventTypeLabel(evt.type)} {evt.type.replace(/_/g, ' ')}</span>
                                    </div>
                                    <div className="hp-event-detail">
                                        {evt.character && <span className="hp-event-char">{evt.character}</span>}
                                        <span>{highlightMatch(evt.detail, query)}</span>
                                    </div>
                                </div>
                            ))}
                        </>
                    )}

                    {/* ══ TECHNIQUES TAB ══ */}
                    {activeTab === 'techniques' && (
                        <>
                            {techniqueStats.length === 0 && (
                                <div className="hp-empty">No technique usage recorded yet.</div>
                            )}
                            {techniqueStats
                                .filter(t => !query || t.name.toLowerCase().includes(query.toLowerCase()))
                                .map((t, i) => (
                                <div key={i} className="hp-result hp-tech-entry">
                                    <div className="hp-tech-row">
                                        <span className="hp-tech-name">⚡ {highlightMatch(t.name, query)}</span>
                                        <span className="hp-tech-count">×{t.count}</span>
                                    </div>
                                    <div className="hp-tech-bar-wrap">
                                        <div 
                                            className="hp-tech-bar" 
                                            style={{ width: `${Math.min(100, (t.count / Math.max(...techniqueStats.map(s => s.count))) * 100)}%` }}
                                        />
                                    </div>
                                </div>
                            ))}
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
