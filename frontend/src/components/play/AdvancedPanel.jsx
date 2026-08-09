import { useRef } from 'react';
import GhostButton from '../ui/GhostButton';
import CustomSelect from '../ui/CustomSelect';
import {
    FONT_MODES,
    PROSE_SIZES,
    importFontFile,
    clearCustomFont,
} from '../../utils/playPreferences';

const LS_DIRECT_STATS = 'ET_ADV_DIRECT_STATS';

export function loadDirectStatPref() {
    try {
        return localStorage.getItem(LS_DIRECT_STATS) === '1';
    } catch {
        return false;
    }
}

export function persistDirectStatPref(v) {
    try {
        localStorage.setItem(LS_DIRECT_STATS, v ? '1' : '0');
    } catch {
        /* ignore */
    }
}

export default function AdvancedPanel({
    tokenEconomyPreset,
    setTokenEconomyPreset,
    smartBgm,
    setSmartBgm,
    smartBgmAutoplay,
    setSmartBgmAutoplay,
    fontMode,
    setFontMode,
    customFont,
    setCustomFont,
    proseSize,
    setProseSize,
    directStatEdit,
    setDirectStatEdit,
    variant = 'play',
    onReplayTour,
}) {
    const isSettings = variant === 'settings';
    const fontInputRef = useRef(null);

    const handleFontImport = async (e) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (!file) return;
        try {
            const font = await importFontFile(file);
            setCustomFont?.(font);
            setFontMode?.('custom');
        } catch (err) {
            window.alert(String(err?.message || err));
        }
    };

    const handleClearFont = () => {
        clearCustomFont();
        setCustomFont?.(null);
        if (fontMode === 'custom') setFontMode?.('neutral');
    };

    return (
        <div
            className={`adv-screen ${isSettings ? 'adv-screen--settings' : ''}`}
            role="region"
            aria-label={isSettings ? 'Settings' : 'Play preferences'}
        >
            {!isSettings ? (
                <header className="adv-screen-head">
                    <div className="adv-screen-head-main">
                        <div className="adv-screen-title-row">
                            <span className="adv-screen-prompt" aria-hidden>
                                {'>'}
                            </span>
                            <h1 className="adv-screen-title">Preferences</h1>
                        </div>
                        <p className="adv-screen-sub">
                            <kbd className="adv-kbd">Esc</kbd> - back
                        </p>
                    </div>
                </header>
            ) : null}

            <div className="adv-body">
                <div className="adv-layout">
                    <div className="adv-section">
                        <div className="adv-block">
                            <div className="adv-label">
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

                            <label className="adv-check">
                                <input type="checkbox" checked={smartBgm} onChange={(e) => setSmartBgm(e.target.checked)} />
                                Smart BGM
                            </label>
                            {smartBgm ? (
                                <label className="adv-check" style={{ marginLeft: '1.25rem' }}>
                                    <input
                                        type="checkbox"
                                        checked={smartBgmAutoplay}
                                        onChange={(e) => setSmartBgmAutoplay(e.target.checked)}
                                    />
                                    Autoplay on match
                                </label>
                            ) : null}

                            <div className="adv-label">
                                Reading font
                                <CustomSelect
                                    value={fontMode}
                                    onChange={setFontMode}
                                    upwards
                                    options={FONT_MODES}
                                />
                            </div>
                            {fontMode === 'custom' ? (
                                <div className="adv-font-import" style={{ marginBottom: '0.85rem' }}>
                                    <input
                                        ref={fontInputRef}
                                        type="file"
                                        accept=".woff2,.woff,.ttf,.otf,font/woff2,font/woff,font/ttf,font/otf"
                                        className="adv-font-import__input"
                                        onChange={(e) => void handleFontImport(e)}
                                    />
                                    <div className="adv-font-import__row">
                                        <GhostButton
                                            type="button"
                                            className="et-studio-btn et-studio-btn--sm"
                                            onClick={() => fontInputRef.current?.click()}
                                        >
                                            {customFont?.name ? 'Replace font file' : 'Import font file'}
                                        </GhostButton>
                                        {customFont?.name ? (
                                            <>
                                                <span className="et-hint adv-font-import__name">{customFont.name}</span>
                                                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={handleClearFont}>
                                                    Remove
                                                </GhostButton>
                                            </>
                                        ) : (
                                            <span className="et-hint">woff, ttf, otf — 4 MB max</span>
                                        )}
                                    </div>
                                </div>
                            ) : null}

                            <div className="adv-label">
                                Prose size
                                <CustomSelect
                                    value={proseSize}
                                    onChange={setProseSize}
                                    upwards
                                    options={PROSE_SIZES}
                                />
                            </div>

                            <label className="adv-check">
                                <input
                                    type="checkbox"
                                    checked={directStatEdit}
                                    onChange={(e) => {
                                        setDirectStatEdit(e.target.checked);
                                        persistDirectStatPref(e.target.checked);
                                    }}
                                />
                                Direct stat editing (god mode)
                            </label>

                            {isSettings && typeof onReplayTour === 'function' ? (
                                <div className="adv-tour-replay" style={{ marginTop: '1.25rem' }}>
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm"
                                        onClick={onReplayTour}
                                    >
                                        Replay product tour
                                    </GhostButton>
                                    <p className="et-hint" style={{ marginTop: '0.4rem' }}>
                                        Spotlight walkthrough of Home, nav, and Settings. Studio and Models use ? in the top-right nav.
                                    </p>
                                </div>
                            ) : null}
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
}
