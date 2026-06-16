import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { STUDIO_TOOLBAR_BTN_CLASS } from '../utils/studioToolbarButton';
import StudioBanner from './StudioBanner';

/** JSON / Form toggle — matches character editor head. */
export function JsonToggleButton({ active, onClick, title = 'Edit as JSON' }) {
    return (
        <GhostButton
            type="button"
            className={STUDIO_TOOLBAR_BTN_CLASS}
            onClick={onClick}
            title={active ? 'Switch to form view' : title}
            aria-expanded={active}
        >
            {active ? 'Form' : 'JSON'}
        </GhostButton>
    );
}

/** Plain JSON textarea — same chrome as character editor JSON mode. */
export function JsonEditorPane({
    value,
    onChange,
    error = '',
    placeholder = 'Paste JSON…',
    rows = 28,
}) {
    return (
        <div className="et-studio-json-editor">
            {error ? <StudioBanner variant="err">{error}</StudioBanner> : null}
            <textarea
                className="et-studio-textarea et-studio-textarea--json"
                value={value}
                onChange={onChange}
                rows={rows}
                spellCheck={false}
                placeholder={placeholder}
            />
        </div>
    );
}

/**
 * config.json / world.json imports under Run Architect.
 * Buttons stay in one row; editor opens below without shifting layout.
 */
export function ArchitectJsonImportBar({ items, rows = 12 }) {
    const [openLabel, setOpenLabel] = useState(null);
    const [text, setText] = useState('');
    const [err, setErr] = useState('');

    const active = items.find((it) => it.label === openLabel);

    const toggle = async (label) => {
        if (openLabel === label) {
            if (!text.trim()) {
                setOpenLabel(null);
                setErr('');
                return;
            }
            const item = items.find((it) => it.label === label);
            try {
                const parsed = JSON.parse(text);
                const applyErr = await item?.onApply?.(parsed);
                if (typeof applyErr === 'string' && applyErr) {
                    setErr(applyErr);
                    return;
                }
                setText('');
                setErr('');
                setOpenLabel(null);
            } catch (e) {
                setErr(e?.message || 'Invalid JSON');
            }
            return;
        }
        setOpenLabel(label);
        setText('');
        setErr('');
    };

    return (
        <div className="et-studio-json-imports et-studio-json-imports--under-architect">
            <div className="et-studio-json-imports__row et-studio-json-imports__row--architect">
                {items.map((item) => (
                    <GhostButton
                        key={item.label}
                        type="button"
                        className={STUDIO_TOOLBAR_BTN_CLASS}
                        onClick={() => { void toggle(item.label); }}
                        aria-expanded={openLabel === item.label}
                    >
                        {item.label}
                    </GhostButton>
                ))}
            </div>
            {openLabel && active ? (
                <JsonEditorPane
                    value={text}
                    onChange={(e) => { setText(e.target.value); setErr(''); }}
                    error={err}
                    placeholder={active.placeholder}
                    rows={rows}
                />
            ) : null}
        </div>
    );
}

export default ArchitectJsonImportBar;
