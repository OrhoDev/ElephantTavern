import AdvancedPanel from '../components/play/AdvancedPanel';
import PrimaryButton from '../components/ui/PrimaryButton';

export function ChatGateView({ onGoHome }) {
    return (
        <div className="setup-wrap et-nav-view">
            <div className="setup-card setup-card--screen et-nav-view__card">
                <h1 className="setup-screen-title">Chat</h1>
                <p className="setup-sub setup-sub--muted">No active simulation. Start or load a run from Home.</p>
                <PrimaryButton type="button" className="setup-btn" onClick={onGoHome}>
                    Go to Home
                </PrimaryButton>
            </div>
        </div>
    );
}

/** Global Settings: same content as the in-session Advanced tab. */
export function SettingsView(props) {
    const { apiBase, ...advancedRest } = props;
    return (
        <div className="et-nav-view et-settings-advanced">
            <AdvancedPanel variant="settings" apiBase={apiBase} {...advancedRest} />
        </div>
    );
}
