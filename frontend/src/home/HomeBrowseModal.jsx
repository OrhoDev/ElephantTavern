import { useMemo, useState } from 'react';
import ModalCloseButton from '../components/ui/ModalCloseButton';

/**
 * Shared Home browse shell — overlay, search, count, card grid.
 * Chats and characters only differ in data prep + card render.
 */
export default function HomeBrowseModal({
    title,
    titleId,
    searchPlaceholder,
    searchAriaLabel,
    items = [],
    filterItem,
    getItemKey,
    noun = 'item',
    emptyHint = 'No matches.',
    onClose,
    renderItem,
}) {
    const [query, setQuery] = useState('');

    const list = Array.isArray(items) ? items : [];

    const filtered = useMemo(() => {
        const q = query.trim().toLowerCase();
        if (!q) return list;
        if (typeof filterItem !== 'function') return list;
        return list.filter((item) => filterItem(item, q));
    }, [list, query, filterItem]);

    const total = list.length;
    const shown = filtered.length;
    const plural = total === 1 ? noun : `${noun}s`;

    return (
        <div className="et-home-deploy-overlay" role="dialog" aria-modal="true" aria-labelledby={titleId}>
            <button type="button" className="et-home-deploy-backdrop" onClick={onClose} aria-label="Close" />
            <div className="et-home-deploy-panel et-home-deploy-panel--browse">
                <div className="et-home-deploy-head">
                    <h2 id={titleId} className="et-home-deploy-title">
                        {title}
                    </h2>
                    <ModalCloseButton onClick={onClose} />
                </div>
                <input
                    className="et-home-browse-search"
                    placeholder={searchPlaceholder}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    aria-label={searchAriaLabel || `Search ${plural}`}
                    autoFocus
                />
                <p className="et-home-browse-count">
                    {shown === total ? `${total} ${plural}` : `${shown} of ${total}`}
                </p>
                <div className="et-home-browse-grid">
                    {shown === 0 ? (
                        <p className="et-home-deploy-hint">{emptyHint}</p>
                    ) : (
                        filtered.map((item, index) => {
                            const key =
                                typeof getItemKey === 'function'
                                    ? getItemKey(item, index)
                                    : String(index);
                            return renderItem?.(item, key);
                        })
                    )}
                </div>
            </div>
        </div>
    );
}
