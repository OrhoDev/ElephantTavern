export default function SetupHub({ onNewRun, onSessions, onWorldBuilder, isDemoMode }) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--hub">
                <h1>ElephantTavern</h1>
                <p className="setup-sub setup-sub--muted">Narrative simulation · panels &amp; stateful play</p>

                {isDemoMode && (
                    <div className="setup-demo-banner">
                        Backend unreachable — demo roster only. Start the API to use your worlds.
                    </div>
                )}

                <nav className="setup-hub-grid" aria-label="Setup choices">
                    <button type="button" className="setup-hub-tile" onClick={onNewRun}>
                        <span className="setup-hub-tile__title">New run</span>
                        <span className="setup-hub-tile__desc">World, character, scene, cast</span>
                    </button>
                    <button type="button" className="setup-hub-tile" onClick={onWorldBuilder}>
                        <span className="setup-hub-tile__title">Worlds &amp; cast</span>
                        <span className="setup-hub-tile__desc">Create worlds and characters without editing JSON</span>
                    </button>
                    <button type="button" className="setup-hub-tile" onClick={onSessions}>
                        <span className="setup-hub-tile__title">Saved sessions</span>
                        <span className="setup-hub-tile__desc">Load, export, or import</span>
                    </button>
                </nav>
            </div>
        </div>
    );
}
