import GhostButton from '../components/ui/GhostButton';
import WelcomeStart from '../home/WelcomeStart';

export default function FirstRunChooser({ apiBase, onBrowseWorlds, onImportComplete, loading }) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--wide">
                <h1 className="setup-screen-title">How do you want to start?</h1>
                <WelcomeStart
                    apiBase={apiBase}
                    onImportComplete={onImportComplete}
                    loading={loading}
                    showAdvancedHint={false}
                />
                <section className="et-first-run-panel et-first-run-panel--browse">
                    <h2 className="et-first-run-panel__title">Browse world packs</h2>
                    <GhostButton
                        type="button"
                        className="setup-hub-tile et-first-run-browse"
                        onClick={onBrowseWorlds}
                        disabled={loading}
                    >
                        <span className="setup-hub-tile__title">Open main menu</span>
                    </GhostButton>
                </section>
            </div>
        </div>
    );
}
