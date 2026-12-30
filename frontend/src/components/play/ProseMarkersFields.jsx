import { useState } from 'react';
import GhostButton from '../ui/GhostButton';
import { DEFAULT_PROSE_MARKERS, proseInputPlaceholder } from '../../utils/proseMarkers';
import {
    DEFAULT_PROSE_COLORS,
    isDefaultProseColors,
    parseProseColorHex,
} from '../../utils/proseColors';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';

const MARKER_ROWS = [
    { role: 'narration', label: 'Narration', hint: 'empty = plain' },
    { role: 'action', label: 'Non-dialogue', hint: '*' },
    { role: 'dialogue', label: 'Dialogue', hint: '"' },
    { role: 'thought', label: 'Thought', hint: 'empty' },
];

const COLOR_ROWS = [
    { role: 'dialogue', label: 'Dialogue' },
    { role: 'thought', label: 'Thought' },
    { role: 'action', label: 'Action' },
    { role: 'emphasis', label: 'Emphasis' },
];

export default function ProseMarkersFields({ className = '' }) {
    const {
        proseMarkers,
        setProseMarkers,
        proseColors,
        setProseColors,
        resetProseColors,
    } = usePlayPreferences();

    const colors = proseColors || DEFAULT_PROSE_COLORS;
    const [hexDrafts, setHexDrafts] = useState({});

    return (
        <div className={`prose-markers-fields ${className}`.trim()}>
            <div className="wing-marker-grid">
                {MARKER_ROWS.map((row) => (
                    <label key={row.role} className="wing-marker-field">
                        <span className="wing-marker-field__label">{row.label}</span>
                        <input
                            type="text"
                            className="wing-search wing-custom-input"
                            value={proseMarkers?.[row.role] ?? DEFAULT_PROSE_MARKERS[row.role]}
                            placeholder={row.hint}
                            maxLength={24}
                            aria-label={`${row.label} wrapper`}
                            onChange={(e) => {
                                setProseMarkers({
                                    ...(proseMarkers || DEFAULT_PROSE_MARKERS),
                                    [row.role]: e.target.value,
                                });
                            }}
                        />
                    </label>
                ))}
            </div>
            <p className="prose-markers-preview">
                {proseInputPlaceholder(proseMarkers)}
            </p>
            <div className="wing-custom-row">
                <GhostButton
                    type="button"
                    className="wing-custom-apply et-btn--sm"
                    onClick={() => setProseMarkers(DEFAULT_PROSE_MARKERS)}
                >
                    Reset markers
                </GhostButton>
            </div>

            <h3 className="prose-color-heading">Prose colors</h3>
            <div className="wing-color-grid">
                {COLOR_ROWS.map((row) => {
                    const value = colors[row.role] || DEFAULT_PROSE_COLORS[row.role];
                    const hexValue = hexDrafts[row.role] ?? value;
                    return (
                        <label key={row.role} className="wing-color-field">
                            <span className="wing-marker-field__label">{row.label}</span>
                            <span className="wing-color-field__controls">
                                <input
                                    type="color"
                                    className="wing-color-swatch"
                                    value={value}
                                    aria-label={`${row.label} color`}
                                    onChange={(e) => {
                                        setHexDrafts((prev) => {
                                            const next = { ...prev };
                                            delete next[row.role];
                                            return next;
                                        });
                                        setProseColors({
                                            ...colors,
                                            [row.role]: e.target.value,
                                        });
                                    }}
                                />
                                <input
                                    type="text"
                                    className="wing-search wing-custom-input wing-color-hex"
                                    value={hexValue}
                                    maxLength={7}
                                    spellCheck={false}
                                    aria-label={`${row.label} hex`}
                                    onChange={(e) => {
                                        const raw = e.target.value;
                                        setHexDrafts((prev) => ({ ...prev, [row.role]: raw }));
                                        const parsed = parseProseColorHex(raw);
                                        if (parsed) {
                                            setProseColors({
                                                ...colors,
                                                [row.role]: parsed,
                                            });
                                        }
                                    }}
                                    onBlur={() => {
                                        setHexDrafts((prev) => {
                                            const next = { ...prev };
                                            delete next[row.role];
                                            return next;
                                        });
                                        setProseColors({
                                            ...colors,
                                            [row.role]: hexValue,
                                        });
                                    }}
                                />
                            </span>
                            <span
                                className={`prose-color-sample prose-color-sample--${row.role}`}
                                style={{
                                    color: isDefaultProseColors(colors) ? `var(--prose-${row.role})` : value,
                                    fontStyle: row.role === 'thought' || row.role === 'action' ? 'italic' : 'normal',
                                    fontWeight: row.role === 'dialogue' ? 500 : row.role === 'emphasis' ? 650 : 400,
                                }}
                            >
                                {row.role === 'thought'
                                    ? 'inner aside'
                                    : row.role === 'action'
                                      ? 'does something'
                                      : row.role === 'emphasis'
                                        ? 'hard hit'
                                        : 'spoken line'}
                            </span>
                        </label>
                    );
                })}
            </div>
            <div className="wing-custom-row">
                <GhostButton
                    type="button"
                    className="wing-custom-apply et-btn--sm"
                    disabled={isDefaultProseColors(colors)}
                    onClick={() => {
                        setHexDrafts({});
                        resetProseColors();
                    }}
                >
                    Reset colors
                </GhostButton>
            </div>
        </div>
    );
}
