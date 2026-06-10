import StudioBanner from './StudioBanner';

/** Full-width raw JSON editor — same chrome as Character / World JSON mode. */
export default function StudioJsonWorkspace({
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
