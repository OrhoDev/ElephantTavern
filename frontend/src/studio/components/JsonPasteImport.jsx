import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { STUDIO_TOOLBAR_BTN_CLASS } from '../utils/studioToolbarButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import { Icons } from '../../components/ui/Icons';

/** Compact inline JSON paste (world editor, schema, sidebar, etc.). */
export default function JsonPasteImport({
    label = 'JSON',
    panelTitle,
    hint,
    placeholder,
    onApply,
    applyLabel = 'Apply',
    busy = false,
    rows = 8,
    className = '',
}) {
    const [open, setOpen] = useState(false);
    const [text, setText] = useState('');
    const [err, setErr] = useState('');

    const close = () => {
        setOpen(false);
        setErr('');
    };

    const apply = async () => {
        setErr('');
        try {
            const parsed = JSON.parse(text);
            await onApply(parsed);
            setText('');
            close();
        } catch (e) {
            setErr(e?.message || 'Invalid JSON');
        }
    };

    const title = panelTitle || (label !== 'JSON' ? label : 'Paste JSON');

    return (
        <div className={`et-studio-json-slot ${open ? 'is-open' : ''} ${className}`.trim()}>
            <GhostButton
                type="button"
                className={STUDIO_TOOLBAR_BTN_CLASS}
                onClick={() => setOpen((v) => !v)}
                title={title}
                aria-expanded={open}
            >
                {label}
            </GhostButton>
            {open ? (
                <div className="et-studio-json-import">
                    <div className="et-studio-json-import__head">
                        <span className="et-studio-field__l">{title}</span>
                        <GhostButton
                            type="button"
                            className="et-icon-action"
                            onClick={close}
                            title="Close"
                            aria-label="Close JSON editor"
                        >
                            <Icons.X aria-hidden />
                        </GhostButton>
                    </div>
                    {hint ? <p className="et-studio-muted et-studio-field__hint">{hint}</p> : null}
                    <textarea
                        className="et-studio-textarea et-studio-textarea--json"
                        rows={rows}
                        value={text}
                        spellCheck={false}
                        placeholder={placeholder}
                        onChange={(e) => { setText(e.target.value); setErr(''); }}
                    />
                    {err ? <p className="et-studio-banner et-studio-banner--err">{err}</p> : null}
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        disabled={!text.trim() || busy}
                        onClick={() => { void apply(); }}
                    >
                        {busy ? 'Working…' : applyLabel}
                    </PrimaryButton>
                </div>
            ) : null}
        </div>
    );
}
