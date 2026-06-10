import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import PrimaryButton from '../../components/ui/PrimaryButton';
import { Icons } from '../../components/ui/Icons';

export default function JsonPasteImport({ label, hint, placeholder, onApply, applyLabel = 'Apply' }) {
    const [open, setOpen] = useState(false);
    const [text, setText] = useState('');
    const [err, setErr] = useState('');

    const apply = () => {
        setErr('');
        try {
            const parsed = JSON.parse(text);
            onApply(parsed);
            setText('');
            setOpen(false);
        } catch (e) {
            setErr(e.message || 'Invalid JSON');
        }
    };

    if (!open) {
        return (
            <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={() => setOpen(true)}>
                {label}
            </GhostButton>
        );
    }

    return (
        <div className="et-studio-json-import">
            <div className="et-studio-json-import__head">
                <span className="et-studio-field__l">{label}</span>
                <GhostButton
                    type="button"
                    className="et-icon-action"
                    onClick={() => { setOpen(false); setErr(''); }}
                    title="Close"
                    aria-label="Close import"
                >
                    <Icons.X aria-hidden />
                </GhostButton>
            </div>
            {hint ? <p className="et-studio-muted et-studio-field__hint">{hint}</p> : null}
            <textarea
                className="et-studio-textarea et-studio-textarea--json"
                rows={10}
                value={text}
                spellCheck={false}
                placeholder={placeholder}
                onChange={(e) => { setText(e.target.value); setErr(''); }}
            />
            {err ? <p className="et-studio-banner et-studio-banner--err">{err}</p> : null}
            <PrimaryButton
                type="button"
                className="et-studio-btn et-studio-btn--primary"
                disabled={!text.trim()}
                onClick={apply}
            >
                {applyLabel}
            </PrimaryButton>
        </div>
    );
}
