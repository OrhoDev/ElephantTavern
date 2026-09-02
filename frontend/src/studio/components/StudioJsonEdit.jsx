import GhostButton from '../../components/ui/GhostButton';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';
import { STUDIO_TOOLBAR_BTN_CLASS } from '../utils/studioToolbarButton';
import StudioBanner from './StudioBanner';

export function JsonPageToggle({ open, onToggle, title = 'Edit as JSON' }) {
    // Raw JSON editing is desktop-only; see JsonPasteImport.jsx.
    if (useNarrowLayout()) return null;
    return (
        <GhostButton
            type="button"
            className={STUDIO_TOOLBAR_BTN_CLASS}
            onClick={onToggle}
            title={open ? 'Back to list' : title}
            aria-expanded={open}
        >
            {open ? 'List' : 'JSON'}
        </GhostButton>
    );
}

/** Full-width raw JSON editor — same chrome as Character / World JSON mode. */
export function StudioJsonWorkspace({
    value,
    onChange,
    error = '',
    placeholder = 'Paste JSON…',
    rows = 28,
}) {
    // Raw JSON editing is desktop-only; see JsonPasteImport.jsx.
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
