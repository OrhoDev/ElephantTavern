import AppLogo from '../components/ui/AppLogo';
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
                <div className="setup-card__brand">
                    <AppLogo size={56} />
                    <h1>ElephantTavern</h1>
                </div>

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
                        Backend offline. Demo roster only. Start the API to use your worlds.
                    </div>
                )}

                <nav className="setup-hub-grid">
                    <GhostButton type="button" className="setup-hub-tile" onClick={onNewRun}>
                        <span className="setup-hub-tile__title">New run</span>
                    </GhostButton>
                    <GhostButton type="button" className="setup-hub-tile" onClick={onWorldBuilder}>
                        <span className="setup-hub-tile__title">Studio</span>
                    </GhostButton>
                    <GhostButton type="button" className="setup-hub-tile" onClick={onSessions}>
                        <span className="setup-hub-tile__title">Saved sessions</span>
                    </GhostButton>
                </nav>
            </div>
        </div>
    );
}
