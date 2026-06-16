/** App-wide list/filter search field — styled via .et-search in components.css */
export default function StudioListSearch({
    value,
    onChange,
    placeholder = 'Search…',
    className = '',
    id,
    'aria-label': ariaLabel = 'Search list',
}) {
    return (
        <input
            id={id}
            type="text"
            className={`et-search ${className}`.trim()}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            placeholder={placeholder}
            spellCheck={false}
            aria-label={ariaLabel}
            autoComplete="off"
            inputMode="search"
        />
    );
}
