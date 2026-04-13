import GhostButton from '../components/ui/GhostButton';

export default function SetupHub({
    onNewRun,
    onSessions,
    onWorldBuilder,
    isDemoMode,
    degradedHealthMessage = null,
    onDismissDegradedHealth = () => {},
}) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--hub">
                <h1>ElephantTavern</h1>

                {degradedHealthMessage ? (
                    <div className="setup-health-banner" role="status">
                        {degradedHealthMessage}
                        <GhostButton
                            type="button"
                            className="setup-health-banner__dismiss"
                            onClick={onDismissDegradedHealth}
                        >
                            ×
                        </GhostButton>
                    </div>
                ) : null}

                {isDemoMode && (
                    <div className="setup-demo-banner">
                        Backend unreachable — demo roster only. Start the API to use your worlds.
                    </div>
                )}

                <nav className="setup-hub-grid">
                    <GhostButton type="button" className="setup-hub-tile" onClick={onNewRun}>
                        <span className="setup-hub-tile__title">New run</span>
                        <span className="setup-hub-tile__desc">World, character, scene</span>
                    </GhostButton>
                    <GhostButton type="button" className="setup-hub-tile" onClick={onWorldBuilder}>
                        <span className="setup-hub-tile__title">Studio</span>
                        <span className="setup-hub-tile__desc">Worlds, characters, techniques</span>
                    </GhostButton>
                    <GhostButton type="button" className="setup-hub-tile" onClick={onSessions}>
                        <span className="setup-hub-tile__title">Saved sessions</span>
                        <span className="setup-hub-tile__desc">Load, export, import</span>
                    </GhostButton>
                </nav>
            </div>
        </div>
    );
}
