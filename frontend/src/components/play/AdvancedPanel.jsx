import { useEffect, useMemo, useState } from 'react';
import SystemsView from '../SystemsView';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';

const LS_DIRECT_STATS = 'ET_ADV_DIRECT_STATS';
const LS_ADV_TAB = 'ET_ADV_PANEL_TAB';
const TAB_KEYS = ['diagnostics', 'preferences', 'session', 'trace'];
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
    directStatEdit,
    setDirectStatEdit,
    chronoState,
    globalInventory,
    /** 'play' = in-session Advanced tab; 'settings' = global Settings (same panels) */
    variant = 'play',
}) {
    const [tab, setTab] = useState(() => {
        try {
            const raw = localStorage.getItem(LS_ADV_TAB);
            return TAB_KEYS.includes(raw) ? raw : 'diagnostics';
        } catch {
            return 'diagnostics';
        }
    });
    const [sessionActionMsg, setSessionActionMsg] = useState('');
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

    useEffect(() => {
        try {
            localStorage.setItem(LS_ADV_TAB, tab);
        } catch {
            /* ignore */
        }
    }, [tab]);

    useEffect(() => {
        if (!sessionActionMsg) return;
        const t = setTimeout(() => setSessionActionMsg(''), 3000);
        return () => clearTimeout(t);
    }, [sessionActionMsg]);

    return (
        <div
            className={`adv-screen ${isSettings ? 'adv-screen--settings' : ''}`}
            role="region"
            aria-label={isSettings ? 'Settings' : 'Advanced simulation controls'}
        >
            {!isSettings ? (
                <header className="adv-screen-head">
                    <div className="adv-screen-head-main">
                        <div className="adv-screen-title-row">
                            <span className="adv-screen-prompt" aria-hidden>
                                {'>'}
                            </span>
                            <h1 className="adv-screen-title">Advanced</h1>
                        </div>
                        <p className="adv-screen-sub">
                            Engine diagnostics, your preferences, and session tools. Press{' '}
                            <kbd className="adv-kbd">Esc</kbd> to return to Chat.
                        </p>
                    </div>
                </header>
            ) : null}

            <div className="adv-tabs adv-tabs--sub" role="tablist" aria-label="Advanced sections">
                {TAB_KEYS.map((k) => (
                    <GhostButton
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
                    </GhostButton>
                ))}
            </div>

            <div className="adv-body">
                <div className="adv-layout">
                    {tab === 'diagnostics' && (
                        <div className="adv-section">
                            <div className="adv-block">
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
                            </div>
                        </div>
                    )}

                    {tab === 'session' && (
                        <div className="adv-section">
                            <div className="adv-block">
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
                                <PrimaryButton
                                    type="button"
                                    className="adv-btn"
                                    disabled={!sessionId}
                                    onClick={() => {
                                        if (!sessionId) {
                                            setSessionActionMsg('No active session to export yet.');
                                            return;
                                        }
                                        onExport?.();
                                        setSessionActionMsg('Export started.');
                                    }}
                                >
                                    Export session
                                </PrimaryButton>
                                <GhostButton
                                    type="button"
                                    className="adv-btn"
                                    disabled={!sessionId}
                                    onClick={async () => {
                                        if (!sessionId) {
                                            setSessionActionMsg('No active session to sync yet.');
                                            return;
                                        }
                                        try {
                                            const result = await onSyncProgression?.();
                                            if (result?.ok === false) {
                                                setSessionActionMsg('Progression sync failed.');
                                                return;
                                            }
                                            setSessionActionMsg('Progression synced.');
                                        } catch {
                                            setSessionActionMsg('Progression sync failed.');
                                        }
                                    }}
                                >
                                    Sync progression
                                </GhostButton>
                                <GhostButton type="button" className="adv-btn adv-btn--danger" onClick={onNewSimulation}>
                                    New simulation (setup)
                                </GhostButton>
                            </div>
                            {sessionActionMsg ? <p className="adv-muted adv-muted--tight">{sessionActionMsg}</p> : null}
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
                            <SystemsView turns={turns} eventLog={eventLog} loading={loading} scene={scene} />
                            </div>
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
}
