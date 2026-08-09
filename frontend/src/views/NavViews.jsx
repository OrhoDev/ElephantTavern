import ModelSettings from '../components/ModelSettings';
import CustomSelect from '../components/ui/CustomSelect';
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

/** Settings: token budget + models. Play prefs live in Chat drawers. */
export function SettingsView({
    apiBase,
    tokenEconomyPreset,
    setTokenEconomyPreset,
}) {
    return (
        <div className="et-nav-view et-settings-advanced">
            <div className="et-settings-pref-strip">
                <div className="et-settings-pref-strip__label">
                    Token budget preset
                    <CustomSelect
                        value={tokenEconomyPreset}
                        onChange={setTokenEconomyPreset}
                        options={[
                            { label: 'Off (default play)', value: 'off' },
                            { label: 'Moderate (free API)', value: 'moderate' },
                            { label: 'Aggressive (Groq TPM)', value: 'aggressive' },
                        ]}
                    />
                </div>
                <p className="et-hint et-settings-pref-strip__hint">
                    Font, Smart BGM, and god mode live in Chat drawers. Use ? for the Models guide.
                </p>
            </div>
            <ModelSettings apiBase={apiBase} />
        </div>
    );
}
