import AuthoringPanel from '../components/AuthoringPanel';
import GhostButton from '../components/ui/GhostButton';

export default function SetupWorldBuilderScreen({ onBack, apiBase, worldName, setWorldName, onRosterRefresh }) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--screen setup-card--wide">
                <GhostButton type="button" className="setup-back et-btn--link" onClick={onBack}>
                    ← Back
                </GhostButton>
                <h1 className="setup-screen-title">Worlds &amp; cast</h1>

                <AuthoringPanel
                    variant="page"
                    apiBase={apiBase}
                    worldName={worldName}
                    setWorldName={setWorldName}
                    onRosterRefresh={onRosterRefresh}
                />
            </div>
        </div>
    );
}
