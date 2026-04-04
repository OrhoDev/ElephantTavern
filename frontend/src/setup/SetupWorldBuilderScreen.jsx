import AuthoringPanel from '../components/AuthoringPanel';

export default function SetupWorldBuilderScreen({ onBack, apiBase, worldName, setWorldName, onRosterRefresh }) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--screen setup-card--wide">
                <button type="button" className="setup-back" onClick={onBack}>
                    ← Back
                </button>
                <h1 className="setup-screen-title">Worlds &amp; cast</h1>
                <p className="setup-sub setup-sub--muted">Writes files under your repo’s worlds folder</p>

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
