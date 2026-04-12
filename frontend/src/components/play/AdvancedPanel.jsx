import { useMemo, useState } from 'react';
import SystemsView from '../SystemsView';
import WorldWebGraph from './WorldWebGraph';

const LS_DIRECT_STATS = 'ET_ADV_DIRECT_STATS';
export function loadDirectStatPref() {
    try {
        return localStorage.getItem(LS_DIRECT_STATS) === '1';
    } catch {
        return false;
    }
}

export function persistDirectStatPref(v) {
    try {
        localStorage.setItem(LS_DIRECT_STATS, v ? '1' : '0');
    } catch {
        /* ignore */
    }
}

export default function AdvancedPanel({
    diagnostics,
    turns,
    eventLog,
    loading,
    scene,
    apiStatus,
    sessionId,
    onExport,
    onSyncProgression,
    onNewSimulation,
    tokenEconomyPreset,
    setTokenEconomyPreset,
    smartBgm,
    setSmartBgm,
    fontMode,
    setFontMode,
    playMode,
    directStatEdit,
    setDirectStatEdit,
    worldName,
    chronoState,
    globalInventory,
    /** 'play' = in-session Advanced tab; 'settings' = global Settings (same panels) */
    variant = 'play',
    apiBase = 'http://127.0.0.1:8000',
}) {
    const [tab, setTab] = useState('diagnostics');
    const [web, setWeb] = useState({ loading: false, error: '', nodes: [], edges: [] });
    const diag = diagnostics || {};

    const filteredEvents = useMemo(() => eventLog || [], [eventLog]);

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

    const eventTypeLabel = (type) => {
        switch (type) {
            case 'technique_used':
                return '⚡';
            case 'combat_impact':
                return '💥';
            case 'spawn':
                return '🔮';
            default:
                return '📝';
        }
    };

    const isSettings = variant === 'settings';

    return (
        <div
            className="adv-screen"
            role="region"
            aria-label={isSettings ? 'Settings' : 'Advanced simulation controls'}
        >
            <header className="adv-screen-head">
                <div className="adv-screen-head-main">
                    <div className="adv-screen-title-row">
                        <span className="adv-screen-prompt" aria-hidden>
                            {'>'}
                        </span>
                        <h1 className="adv-screen-title">{isSettings ? 'Settings' : 'Advanced'}</h1>
                    </div>
                    <p className="adv-screen-sub">
                        {isSettings ? (
                            <>
                                Diagnostics, preferences, session tools, systems trace, and world web — the same panels
                                as the in-session <strong>Advanced</strong> tab. Use the top bar to switch to{' '}
                                <strong>Chat</strong> when you have a run open.
                            </>
                        ) : (
                            <>
                                Engine diagnostics, your preferences, and session tools. Press{' '}
                                <kbd className="adv-kbd">Esc</kbd> to return to Chat.
                            </>
                        )}
                    </p>
                </div>
            </header>

            <div className="adv-tabs adv-tabs--sub" role="tablist" aria-label="Advanced sections">
                {['diagnostics', 'preferences', 'session', 'trace', 'web'].map((k) => (
                    <button
                        key={k}
                        type="button"
                        role="tab"
                        aria-selected={tab === k}
                        className={`adv-tab ${tab === k ? 'active' : ''}`}
                        onClick={() => setTab(k)}
                    >
                        {k === 'diagnostics' && 'Diagnostics'}
                        {k === 'preferences' && 'Preferences'}
                        {k === 'session' && 'Session'}
                        {k === 'trace' && 'Systems trace'}
                        {k === 'web' && 'World web'}
                    </button>
                ))}
            </div>

            <div className="adv-body">
                <div className="adv-layout">
                    {tab === 'diagnostics' && (
                        <div className="adv-section">
                            <div className="adv-block">
                                <p className="adv-hint">
                                    Snapshot from the last engine response: tokens, validation, retrieval, and grounding.
                                    Expand raw JSON when you need the full payload.
                                </p>
                                <div className="adv-diag-grid">
                                <div className="adv-diag-cell">
                                    <span className="adv-dk">Turn tokens</span>
                                    <span className="adv-dv">
                                        {(Number(diag?.token_totals_this_turn?.prompt || 0) +
                                            Number(diag?.token_totals_this_turn?.completion || 0)) ||
                                            0}
                                    </span>
                                </div>
                                <div className="adv-diag-cell">
                                    <span className="adv-dk">Session tokens</span>
                                    <span className="adv-dv">
                                        {(Number(diag?.token_totals_session?.prompt || 0) +
                                            Number(diag?.token_totals_session?.completion || 0)) ||
                                            0}
                                    </span>
                                </div>
                                <div className="adv-diag-cell">
                                    <span className="adv-dk">Tier</span>
                                    <span className="adv-dv">{diag?.tier ?? '—'}</span>
                                </div>
                                <div className="adv-diag-cell">
                                    <span className="adv-dk">Validation</span>
                                    <span className="adv-dv">{diag?.validation_verdict ?? '—'}</span>
                                </div>
                                <div className="adv-diag-cell">
                                    <span className="adv-dk">Grounding</span>
                                    <span className="adv-dv">
                                        {diag?.truth_checks?.enabled === false
                                            ? 'off'
                                            : diag?.truth_checks?.ok === false
                                              ? `${diag.truth_checks.violations?.length || 0} issue(s)`
                                              : 'ok'}
                                    </span>
                                </div>
                                <div className="adv-diag-cell">
                                    <span className="adv-dk">RAG path</span>
                                    <span className="adv-dv">{diag?.retrieval?.path || '—'}</span>
                                </div>
                                </div>
                            </div>

                            <div className="adv-block">
                                <details className="adv-details">
                                    <summary>Raw diagnostics (JSON)</summary>
                                    <pre className="adv-pre">{JSON.stringify(diag, null, 2)}</pre>
                                </details>
                            </div>

                            <div className="adv-block">
                            <h3 className="adv-h3">Event log</h3>
                            <p className="adv-muted adv-muted--tight">Recent simulation events (last 80).</p>
                            <div className="adv-events">
                                {filteredEvents.length === 0 && <p className="adv-muted">No events yet.</p>}
                                {filteredEvents.slice(-80).map((evt, i) => (
                                    <div key={i} className="adv-event-row">
                                        <span className="adv-et">T{evt.turn}</span>
                                        <span className="adv-ety">
                                            {eventTypeLabel(evt.type)} {evt.type?.replace(/_/g, ' ')}
                                        </span>
                                        <span className="adv-ed">{evt.detail}</span>
                                    </div>
                                ))}
                            </div>
                            </div>

                            <div className="adv-block">
                            <h3 className="adv-h3">Technique usage</h3>
                            <div className="adv-events">
                                {techniqueStats.length === 0 && <p className="adv-muted">No technique stats yet.</p>}
                                {techniqueStats.map((t, i) => {
                                    const maxC = Math.max(...techniqueStats.map((s) => s.count), 1);
                                    return (
                                        <div key={i} className="adv-tech-row">
                                            <span className="adv-tn">⚡ {t.name}</span>
                                            <span className="adv-tc">×{t.count}</span>
                                            <div className="adv-tbar">
                                                <div className="adv-tfill" style={{ width: `${(t.count / maxC) * 100}%` }} />
                                            </div>
                                        </div>
                                    );
                                })}
                            </div>
                            </div>
                        </div>
                    )}

                    {tab === 'preferences' && (
                        <div className="adv-section">
                            <div className="adv-block">
                                <p className="adv-hint">
                                    These settings are saved on this browser. Token budget applies the next time you start
                                    a run from setup.
                                </p>
                            <label className="adv-label">
                                Token budget preset
                                <select
                                    className="adv-select"
                                    value={tokenEconomyPreset}
                                    onChange={(e) => setTokenEconomyPreset(e.target.value)}
                                >
                                    <option value="off">Off — full prompts</option>
                                    <option value="moderate">Moderate — smaller context</option>
                                    <option value="aggressive">Aggressive — minimal (skips referee LLM)</option>
                                </select>
                            </label>
                            <p className="adv-muted">
                                Saved automatically. Applies the next time you start a run from setup (init payload).
                            </p>

                            <label className="adv-check">
                                <input type="checkbox" checked={smartBgm} onChange={(e) => setSmartBgm(e.target.checked)} />
                                Smart BGM (pick track from narration mood)
                            </label>

                            <label className="adv-label">
                                Reading font
                                <select className="adv-select" value={fontMode} onChange={(e) => setFontMode(e.target.value)}>
                                    <option value="neutral">Neutral (UI / readable)</option>
                                    <option value="jjk">Themed display</option>
                                </select>
                            </label>

                            <label className="adv-check">
                                <input
                                    type="checkbox"
                                    checked={directStatEdit}
                                    onChange={(e) => {
                                        setDirectStatEdit(e.target.checked);
                                        persistDirectStatPref(e.target.checked);
                                    }}
                                />
                                Enable direct stat editing & “leave scene” on roster cards (god-mode)
                            </label>
                            <p className="adv-muted">
                                Applies immediately to the Player drawer and Social roster. When off, stats are read-only and
                                “Leave scene” is hidden.
                            </p>

                            <p className="adv-muted">
                                Inference mode ({playMode === 'local' ? 'Ollama on this PC' : 'Groq cloud'}) is chosen in
                                New run → Advanced. Switching requires a new session.
                            </p>
                            </div>
                        </div>
                    )}

                    {tab === 'session' && (
                        <div className="adv-section">
                            <div className="adv-block">
                                <p className="adv-hint">
                                    Export or sync your session, or return to setup for a new simulation. “New simulation”
                                    clears the current run.
                                </p>
                            <h3 className="adv-h3">Chrono tracker</h3>
                            <p className="adv-muted">
                                {chronoState?.enabled
                                    ? `Day ${chronoState.day || 1} · ${String(Math.floor((chronoState.minutes || 0) / 60)).padStart(2, '0')}:${String((chronoState.minutes || 0) % 60).padStart(2, '0')}`
                                    : 'Chrono tracker is disabled for this run.'}
                            </p>
                            <h3 className="adv-h3">Global inventory</h3>
                            <p className="adv-muted">
                                {Array.isArray(globalInventory) && globalInventory.length > 0
                                    ? globalInventory
                                          .slice(0, 18)
                                          .map((it) =>
                                              typeof it === 'string'
                                                  ? it
                                                  : `${it.name || it.id || '?'}${Number(it.qty || 1) !== 1 ? ` ×${it.qty}` : ''}`,
                                          )
                                          .join(', ')
                                    : 'No global items yet. Use /gadd and /guse.'}
                            </p>
                            <div className="adv-actions">
                                <button type="button" className="adv-btn" onClick={onExport}>
                                    Export session
                                </button>
                                <button type="button" className="adv-btn" onClick={onSyncProgression}>
                                    Sync progression
                                </button>
                                <button type="button" className="adv-btn adv-btn--danger" onClick={onNewSimulation}>
                                    New simulation (setup)
                                </button>
                            </div>
                            <div className="adv-api">
                                <div className="adv-api-row">
                                    <span>API status</span>
                                    <span className={apiStatus?.groq === 'ACTIVE' ? 'adv-ok' : 'adv-warn'}>
                                        {apiStatus?.groq || '—'}
                                    </span>
                                </div>
                                {sessionId && (
                                    <div className="adv-sid">
                                        <span>Session ID</span>
                                        <code>{sessionId}</code>
                                    </div>
                                )}
                            </div>
                            </div>
                        </div>
                    )}

                    {tab === 'trace' && (
                        <div className="adv-section adv-trace-wrap">
                            <div className="adv-block">
                            <p className="adv-hint">
                                Turn-by-turn breakdown: retrieval, dialogue bank, validation, and state deltas. Scroll inside
                                the panel if the list is long.
                            </p>
                            <SystemsView turns={turns} eventLog={eventLog} loading={loading} scene={scene} />
                            </div>
                        </div>
                    )}
                    {tab === 'web' && (
                        <div className="adv-section">
                            <div className="adv-block">
                                <p className="adv-hint">
                                    Relationship and scene graph from current runtime state. Useful for cleaning up
                                    context and spotting incorrect links.
                                </p>
                                <div className="adv-actions">
                                    <button
                                        type="button"
                                        className="adv-btn"
                                        onClick={async () => {
                                            try {
                                                setWeb((w) => ({ ...w, loading: true, error: '' }));
                                                const res = await fetch(`${apiBase.replace(/\/$/, '')}/api/world_web`);
                                                const data = await res.json();
                                                if (!res.ok) throw new Error(data?.detail || 'Failed to load world web');
                                                setWeb({ loading: false, error: '', nodes: data.nodes || [], edges: data.edges || [] });
                                            } catch (e) {
                                                setWeb({ loading: false, error: String(e), nodes: [], edges: [] });
                                            }
                                        }}
                                    >
                                        Refresh graph
                                    </button>
                                </div>
                                {web.error && <p className="adv-muted">{web.error}</p>}
                                {web.loading && <p className="adv-muted">Loading world web…</p>}
                                {!web.loading && !web.error && (
                                    <>
                                        <p className="adv-muted">
                                            World: {worldName || '—'} · Nodes: {web.nodes.length} · Edges: {web.edges.length}
                                        </p>
                                        {web.nodes.length === 0 && web.edges.length === 0 ? (
                                            <div className="adv-pre" style={{ maxHeight: 360 }}>Graph is empty. Click Refresh graph.</div>
                                        ) : (
                                            <WorldWebGraph nodes={web.nodes} edges={web.edges} />
                                        )}
                                    </>
                                )}
                            </div>
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
}
