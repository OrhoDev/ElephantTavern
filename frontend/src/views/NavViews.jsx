import { useState } from 'react';
import AdvancedPanel from '../components/play/AdvancedPanel';
import ModelSettings from '../components/ModelSettings';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';

export function ChatGateView({ onGoHome }) {
    return (
        <div className="setup-wrap et-nav-view">
            <div className="setup-card setup-card--screen et-nav-view__card">
                <h1 className="setup-screen-title">Chat</h1>
                <PrimaryButton type="button" className="setup-btn" onClick={onGoHome}>
                    Go to Home
                </PrimaryButton>
            </div>
        </div>
    );
}

const SETTINGS_TABS = [
    { id: 'advanced', label: 'Advanced' },
    { id: 'models',   label: 'Models & Cost' },
];

/** Global Settings: Advanced tab + new Models routing tab. */
export function SettingsView(props) {
    const { apiBase, activeTab, onTabChange, ...advancedRest } = props;
    const [localTab, setLocalTab] = useState('advanced');
    const tab = activeTab || localTab;
    const setTab = onTabChange || setLocalTab;

    return (
        <div className="et-nav-view et-settings-advanced">
            <div className="et-settings-tabs">
                {SETTINGS_TABS.map((t) => (
                    <GhostButton
                        key={t.id}
                        type="button"
                        className={`et-settings-tab${tab === t.id ? ' active' : ''}`}
                        onClick={() => setTab(t.id)}
                    >
                        {t.label}
                    </GhostButton>
                ))}
            </div>
            {tab === 'advanced' && (
                <AdvancedPanel variant="settings" apiBase={apiBase} {...advancedRest} />
            )}
            {tab === 'models' && (
                <ModelSettings apiBase={apiBase} />
            )}
        </div>
    );
}
