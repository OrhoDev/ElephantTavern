import ModelSettings from '../components/ModelSettings';
import PhoneAccess from '../components/PhoneAccess';
import CustomSelect from '../components/ui/CustomSelect';
import PrimaryButton from '../components/ui/PrimaryButton';
import { usePlayPreferences } from '../context/PlayPreferencesProvider';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { isHostBrowser } from '../utils/pairToken';
import { FONT_MODES, PROSE_SIZES } from '../utils/playPreferences';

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

/**
 * Phone settings. Keys, model routing, budgets and pairing are localhost-only on
 * the server, so a phone can neither read nor change them — showing them would
 * only produce dead controls and 403s. What is left is device-local: it lives in
 * localStorage on this phone and applies to this browser only.
 */
function MobileSettingsView() {
    const {
        fontMode,
        setFontMode,
        proseSize,
        setProseSize,
        smartBgm,
        setSmartBgm,
        smartBgmAutoplay,
        setSmartBgmAutoplay,
    } = usePlayPreferences();

    // "Custom import" needs a font file picked on the desktop panel.
    const fontOptions = FONT_MODES.filter((o) => o.value !== 'custom' || fontMode === 'custom');

    return (
        <div className="et-nav-view et-settings-advanced et-mobile-settings">
            <section className="et-mobile-settings__group">
                <h2 className="et-mobile-settings__title">Reading</h2>
                <label className="et-mobile-settings__field">
                    <span className="et-mobile-settings__label">Text size</span>
                    <CustomSelect value={proseSize} onChange={setProseSize} options={PROSE_SIZES} />
                </label>
                <label className="et-mobile-settings__field">
                    <span className="et-mobile-settings__label">Font</span>
                    <CustomSelect value={fontMode} onChange={setFontMode} options={fontOptions} />
                </label>
                {/* Same prose vars a turn uses, so the choice is visible right here. */}
                <p className="et-mobile-settings__preview">
                    She stepped through the gate. <em>&quot;We should keep moving.&quot;</em>
                </p>
            </section>

            <section className="et-mobile-settings__group">
                <h2 className="et-mobile-settings__title">Audio</h2>
                <label className="et-mobile-settings__check">
                    <input
                        type="checkbox"
                        checked={Boolean(smartBgm)}
                        onChange={(e) => setSmartBgm(e.target.checked)}
                    />
                    <span>Scene music</span>
                </label>
                <label className="et-mobile-settings__check">
                    <input
                        type="checkbox"
                        checked={Boolean(smartBgmAutoplay)}
                        onChange={(e) => setSmartBgmAutoplay(e.target.checked)}
                    />
                    <span>Start music automatically</span>
                </label>
                <p className="et-mobile-settings__hint">
                    These apply to this device only.
                </p>
            </section>

            <section className="et-mobile-settings__group">
                <h2 className="et-mobile-settings__title">Engine settings</h2>
                <p className="et-mobile-settings__hint">
                    Change model routing and other settings on the device running ElephantTavern&apos;s
                    server.
                </p>
            </section>
        </div>
    );
}

/** Settings: token budget + models. Play prefs live in Chat drawers. */
export function SettingsView({ apiBase, tokenEconomyPreset, setTokenEconomyPreset }) {
    const narrow = useNarrowLayout();
    const isHost = isHostBrowser();

    if (narrow || !isHost) return <MobileSettingsView />;

    return (
        <div className="et-nav-view et-settings-advanced">
            <PhoneAccess apiBase={apiBase} />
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
            </div>
            <ModelSettings apiBase={apiBase} />
        </div>
    );
}
