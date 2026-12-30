import { useRef, useState } from 'react';
import CustomSelect from '../ui/CustomSelect';
import GhostButton from '../ui/GhostButton';
import { useNotifications } from '../../context/NotificationContext';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';
import { FONT_MODES, PROSE_SIZES } from '../../utils/playPreferences';
import { DEFAULT_LOOK, isLightLook, LINE_SPACINGS, STORY_WIDTHS, THEMES } from '../../utils/look';
import { readLookFile, saveLookFile } from '../../utils/lookFile';

function Field({ label, children }) {
    return (
        <label className="et-look__field">
            <span className="wing-marker-field__label">{label}</span>
            {children}
        </label>
    );
}

/** Settings → Look. Everything here belongs to this device, not to a chat. */
export default function LookFields() {
    const {
        look, setLook, fontMode, setFontMode, proseSize, setProseSize, proseColors, setProseColors, resetProseColors,
    } = usePlayPreferences();
    const { notify } = useNotifications();
    const fileRef = useRef(null);
    const [cssDraft, setCssDraft] = useState(null);
    const css = cssDraft ?? look.css;
    const fonts = FONT_MODES.filter((o) => o.value !== 'custom' || fontMode === 'custom');

    const openFile = async (file) => {
        if (!file) return;
        try {
            const next = await readLookFile(file);
            setLook(next.look);
            setCssDraft(null);
            if (next.fontMode && next.fontMode !== 'custom') setFontMode(next.fontMode);
            if (next.proseSize) setProseSize(next.proseSize);
            if (next.proseColors) setProseColors(next.proseColors);
            notify(next.look.css ? 'Look loaded. It brings its own CSS.' : 'Look loaded.', 'success');
        } catch (e) {
            notify(e.message || 'That file is not a look.', 'error');
        }
    };

    return (
        <div className="et-look">
            <div className="et-look__grid">
                <Field label="Theme">
                    <CustomSelect value={look.theme} onChange={(theme) => setLook({ ...look, theme })} options={THEMES} />
                </Field>
                <Field label="Story width">
                    <CustomSelect value={look.width} onChange={(width) => setLook({ ...look, width })} options={STORY_WIDTHS} />
                </Field>
                <Field label="Text size">
                    <CustomSelect value={proseSize} onChange={setProseSize} options={PROSE_SIZES} />
                </Field>
                <Field label="Line spacing">
                    <CustomSelect value={look.lines} onChange={(lines) => setLook({ ...look, lines })} options={LINE_SPACINGS} />
                </Field>
                <Field label="Font">
                    <CustomSelect value={fontMode} onChange={setFontMode} options={fonts} />
                </Field>
                <Field label="Button color">
                    <span className="wing-color-field__controls">
                        <input
                            type="color"
                            className="wing-color-swatch"
                            value={look.accent || (isLightLook(look) ? '#26262a' : '#e4e4e7')}
                            aria-label="Button color"
                            onChange={(e) => setLook({ ...look, accent: e.target.value })}
                        />
                        <GhostButton type="button" className="et-btn--sm" disabled={!look.accent} onClick={() => setLook({ ...look, accent: '' })}>
                            Default
                        </GhostButton>
                    </span>
                </Field>
            </div>
            <p className="et-look__preview rt-narr">
                She stepped through the gate and counted the lanterns twice.{' '}
                <span className="prose-color-sample--dialogue">&quot;We should keep moving.&quot;</span>
            </p>

            <details className="et-look__css">
                <summary>Your own CSS</summary>
                <p className="et-ms-cost-note">
                    Changes how anything in the app looks. If a rule hides something you need, open the app with{' '}
                    <code>/?plain</code> at the end of its address, and your CSS stays out.
                </p>
                <textarea
                    className="setup-input et-look__css-text"
                    value={css}
                    rows={10}
                    spellCheck={false}
                    aria-label="Your own CSS"
                    placeholder={':root { --bg: #10131a; }\n.rt-narr { letter-spacing: 0.01em; }'}
                    onChange={(e) => setCssDraft(e.target.value)}
                />
                <div className="wing-custom-row">
                    <GhostButton type="button" className="et-btn--sm" disabled={css === look.css} onClick={() => { setLook({ ...look, css }); setCssDraft(null); }}>
                        Use this CSS
                    </GhostButton>
                </div>
            </details>

            <div className="wing-custom-row et-look__files">
                <GhostButton type="button" className="et-btn--sm" onClick={() => saveLookFile({ look, fontMode, proseSize, proseColors })}>
                    Save look as a file
                </GhostButton>
                <GhostButton type="button" className="et-btn--sm" onClick={() => fileRef.current?.click()}>
                    Load a look
                </GhostButton>
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    onClick={() => { setLook(DEFAULT_LOOK); setCssDraft(null); setFontMode('neutral'); setProseSize('comfortable'); resetProseColors(); }}
                >
                    Back to default
                </GhostButton>
                <input
                    ref={fileRef}
                    type="file"
                    accept=".json,application/json"
                    hidden
                    onChange={(e) => { void openFile(e.target.files?.[0]); e.target.value = ''; }}
                />
            </div>
        </div>
    );
}
