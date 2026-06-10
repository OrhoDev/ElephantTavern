/**
 * Unified list row chrome - relationship container is the visual reference.
 */
export function EtRowList({ className = '', children }) {
    return (
        <ul className={`et-row-list ${className}`.trim()}>
            {children}
        </ul>
    );
}

export function EtRowItem({ children }) {
    return <li className="et-row-list__item">{children}</li>;
}

export function EtRow({
    className = '',
    size = '',
    clickable = false,
    onClick,
    lead = null,
    actions = null,
    children,
}) {
    const cls = [
        'et-row',
        size === 'sm' ? 'et-row--sm' : '',
        clickable ? 'et-row--clickable' : '',
        className,
    ].filter(Boolean).join(' ');

    const handleClick = clickable && onClick
        ? (e) => {
            if (e.target.closest('button, a, input, textarea, select, label')) return;
            onClick(e);
        }
        : undefined;

    return (
        <div
            className={cls}
            onClick={handleClick}
            role={clickable ? 'button' : undefined}
            tabIndex={clickable ? 0 : undefined}
            onKeyDown={clickable && onClick ? (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onClick(e);
                }
            } : undefined}
        >
            {lead ? <div className="et-row__lead">{lead}</div> : null}
            <div className="et-row__body">{children}</div>
            {actions ? <div className="et-row__actions">{actions}</div> : null}
        </div>
    );
}

export function EtRowTag({ children }) {
    return <span className="et-row__tag">{children}</span>;
}

/** Single-line title row: name, optional inline tags, trailing muted detail. */
export function EtRowLine({ title, trail = null, children }) {
    return (
        <div className="et-row__line">
            <span className="et-row__title">{title}</span>
            {children}
            {trail ? <span className="et-row__trail">{trail}</span> : null}
        </div>
    );
}
