import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';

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
                <GhostButton type="button" className="setup-back et-btn--link" onClick={onBack}>
                    ← Back
                </GhostButton>
                <h1 className="setup-screen-title">Saved sessions</h1>

                <div className="session-section" style={{ marginTop: '1rem', border: 'none', padding: 0 }}>
                    {savedSessions.length > 0 ? (
                        <>
                            <div className="session-list">
                                {savedSessions.map((s) => (
                                    <div key={s.session_id} className="session-card">
                                        <div className="sc-top">
                                            <span className="sc-label">{s.label || s.session_id}</span>
                                            <div style={{ display: 'flex', gap: '4px' }}>
                                                <GhostButton
                                                    type="button"
                                                    className="sc-export et-btn--sm et-btn--icon"
                                                    onClick={() => exportSession(s.session_id)}
                                                    title="Export"
                                                >
                                                    ↓
                                                </GhostButton>
                                                <GhostButton
                                                    type="button"
                                                    className="sc-delete et-btn--sm et-btn--icon et-btn--danger"
                                                    onClick={() => deleteSession(s.session_id)}
                                                    title="Delete"
                                                >
                                                    ✕
                                                </GhostButton>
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
                                        <PrimaryButton
                                            type="button"
                                            className="sc-load et-btn--sm et-btn--block"
                                            onClick={() => loadSession(s.session_id)}
                                            disabled={loading}
                                        >
                                            Load
                                        </PrimaryButton>
                                    </div>
                                ))}
                            </div>
                            <PrimaryButton type="button" className="setup-btn" onClick={importSession}>
                                Import session file
                            </PrimaryButton>
                        </>
                    ) : (
                        <PrimaryButton type="button" className="setup-btn" onClick={importSession}>
                            Import session file
                        </PrimaryButton>
                    )}
                </div>
            </div>
        </div>
    );
}
