import { useState, useRef, useEffect } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';
import { STUDIO_TOOLBAR_BTN_CLASS } from '../utils/studioToolbarButton';
import StudioBanner from './StudioBanner';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';

/* Raw-JSON authoring is desktop work: a phone has no comfortable way to edit a
   deeply nested document, and every one of these panes is a wide monospace
   textarea. The entry points simply do not exist in narrow layouts. */

/** JSON / Form toggle — matches character editor head. */
export function JsonToggleButton({ active, onClick, title = 'Edit as JSON' }) {
    if (useNarrowLayout()) return null;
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
    if (useNarrowLayout()) return null;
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
 * config.json / world.json imports under Generate with AI.
 * Buttons stay in one row; editor opens below without shifting layout.
 * Each label keeps its own paste buffer so switching files does not mix content.
 */
export function ArchitectJsonImportBar({ items, rows = 12 }) {
    const narrow = useNarrowLayout();
    const [openLabel, setOpenLabel] = useState(null);
    const [buffers, setBuffers] = useState({});
    const [err, setErr] = useState('');

    const itemsRef = useRef(items);
    useEffect(() => {
        itemsRef.current = items;
    }, [items]);
    const active = items.find((it) => it.label === openLabel);
    const text = openLabel ? String(buffers[openLabel] ?? '') : '';

    useDebouncedEffect(() => {
        if (!openLabel || !text.trim()) return;
        const item = itemsRef.current.find((it) => it.label === openLabel);
        if (!item?.onApply) return;
        try {
            const parsed = JSON.parse(text);
            void (async () => {
                const applyErr = await item.onApply(parsed);
                if (typeof applyErr === 'string' && applyErr) {
                    setErr(applyErr);
                } else {
                    setErr('');
                }
            })();
        } catch (e) {
            setErr(e?.message || 'Invalid JSON');
        }
    }, [openLabel, text], 700);

    const toggle = (label) => {
        if (openLabel === label) {
            setOpenLabel(null);
            setErr('');
            return;
        }
        setOpenLabel(label);
        setErr('');
    };

    if (narrow) return null;

    return (
        <div className="et-studio-json-imports et-studio-json-imports--under-architect">
            <div className="et-studio-json-imports__row et-studio-json-imports__row--architect">
                {items.map((item) => {
                    const isOpen = openLabel === item.label;
                    return (
                        <GhostButton
                            key={item.label}
                            type="button"
                            className={`${STUDIO_TOOLBAR_BTN_CLASS}${isOpen ? ' is-active' : ''}`}
                            onClick={() => { toggle(item.label); }}
                            aria-expanded={isOpen}
                            aria-pressed={isOpen}
                        >
                            {item.label}
                        </GhostButton>
                    );
                })}
            </div>
            {openLabel && active ? (
                <JsonEditorPane
                    key={openLabel}
                    value={text}
                    onChange={(e) => {
                        const next = e.target.value;
                        setBuffers((prev) => ({ ...prev, [openLabel]: next }));
                        setErr('');
                    }}
                    error={err}
                    placeholder={active.placeholder}
                    rows={rows}
                />
            ) : null}
        </div>
    );
}

export default ArchitectJsonImportBar;
