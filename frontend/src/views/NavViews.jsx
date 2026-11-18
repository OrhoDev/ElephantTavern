import ModelSettings from '../components/ModelSettings';
import PhoneAccess from '../components/PhoneAccess';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import ProseMarkersFields from '../components/play/ProseMarkersFields';
import { usePlayPreferences } from '../context/PlayPreferencesProvider';
import { isHostBrowser } from '../utils/pairToken';
import { FONT_MODES, PROSE_SIZES } from '../utils/playPreferences';
import { useNarrowLayout } from '../hooks/useNarrowLayout';

export function ChatGateView({ onGoHome, onResumeLatest }) {
    const canResume = typeof onResumeLatest === 'function';
    return (
        <div className="setup-wrap et-nav-view">
            <div className="setup-card setup-card--screen et-nav-view__card">
                <h1 className="setup-screen-title">Chat</h1>
                <p className="setup-sub setup-sub--muted">
                    {canResume
                        ? 'No live session here. Resume your latest chat, or go Home to deploy.'
                        : 'No chat yet. Go Home to deploy a world or start Talk.'}
                </p>
                {canResume ? (
                    <PrimaryButton type="button" className="setup-btn" onClick={onResumeLatest}>
                        Resume latest
                    </PrimaryButton>
                ) : null}
                {canResume ? (
                    <GhostButton type="button" className="setup-btn" onClick={onGoHome}>
                        Go to Home
                    </GhostButton>
                ) : (
                    <PrimaryButton type="button" className="setup-btn" onClick={onGoHome}>
                        Go to Home
                    </PrimaryButton>
                )}
            </div>
        </div>
    );
}

/**
 * Phone settings. Keys, model routing, budgets and pairing are localhost-only on
 * the server, so a phone can neither read nor change them — showing them would
 * only produce dead controls and 403s. Device-local prefs (reading, audio, prose
 * colors) live in this browser's localStorage. Writing markers are app-wide on
 * the engine and are not host-guarded, so markers + colors stay editable here too.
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
                <p className="et-mobile-settings__preview">
                    She stepped through the gate. <em>&quot;We should keep moving.&quot;</em>
                </p>
            </section>

            <section className="et-mobile-settings__group" data-et-tour="settings-prose-markers">
                <h2 className="et-mobile-settings__title">Writing style</h2>
                <ProseMarkersFields />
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
            </section>

            <section className="et-mobile-settings__group">
                <h2 className="et-mobile-settings__title">Engine settings</h2>
                <p className="et-mobile-settings__hint">
                    Set models on the host device.
                </p>
            </section>
        </div>
    );
}

/** Single settings page: writing, keys, routing, embeddings, budget. */
export function SettingsView({
    apiBase,
    onResetSetup = null,
}) {
    const narrow = useNarrowLayout();
    if (!isHostBrowser()) return <MobileSettingsView />;

    return (
        <div className="et-nav-view et-settings-advanced">
            {narrow ? null : <PhoneAccess apiBase={apiBase} />}
            <ModelSettings
                apiBase={apiBase}
                onResetSetup={onResetSetup}
            />
        </div>
    );
}
