export default function SetupSessionsScreen({
    onBack,
    savedSessions,
    loadSession,
    deleteSession,
    exportSession,
    importSession,
    loading,
}) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--screen setup-card--sessions">
                <button type="button" className="setup-back" onClick={onBack}>
                    ← Back
                </button>
                <h1 className="setup-screen-title">Saved sessions</h1>
                <p className="setup-sub setup-sub--muted">Load a previous run or bring in a file</p>

                <div className="session-section" style={{ marginTop: '1rem', border: 'none', padding: 0 }}>
                    {savedSessions.length > 0 ? (
                        <>
                            <div className="session-list">
                                {savedSessions.map((s) => (
                                    <div key={s.session_id} className="session-card">
                                        <div className="sc-top">
                                            <span className="sc-label">{s.label || s.session_id}</span>
                                            <div style={{ display: 'flex', gap: '4px' }}>
                                                <button
                                                    type="button"
                                                    className="sc-export btn-knt"
                                                    onClick={() => exportSession(s.session_id)}
                                                    title="Export"
                                                >
                                                    ↓
                                                </button>
                                                <button
                                                    type="button"
                                                    className="sc-delete btn-knt"
                                                    onClick={() => deleteSession(s.session_id)}
                                                >
                                                    ✕
                                                </button>
                                            </div>
                                        </div>
                                        <div className="sc-meta">
                                            <span>{s.world}</span>
                                            <span>Turn {s.turn_count}</span>
                                            <span>{s.user_character}</span>
                                        </div>
                                        <div className="sc-meta">
                                            <span>{s.updated_at ? new Date(s.updated_at).toLocaleDateString() : ''}</span>
                                        </div>
                                        <button
                                            type="button"
                                            className="sc-load btn-knt"
                                            onClick={() => loadSession(s.session_id)}
                                            disabled={loading}
                                        >
                                            Load
                                        </button>
                                    </div>
                                ))}
                            </div>
                            <button
                                type="button"
                                className="setup-btn"
                                onClick={importSession}
                                style={{ marginTop: '1rem', background: '#222', fontSize: '1rem' }}
                            >
                                Import session file
                            </button>
                        </>
                    ) : (
                        <button
                            type="button"
                            className="setup-btn"
                            onClick={importSession}
                            style={{ background: '#222', fontSize: '1rem' }}
                        >
                            Import session file
                        </button>
                    )}
                </div>
            </div>
        </div>
    );
}
