import { useCallback, useMemo } from 'react';
import HomeCardButton from '../components/ui/HomeCardButton';
import HomeBrowseModal from './HomeBrowseModal';
import { deployPlayerLabel, loadDeployPrefs } from '../utils/deployPrefs';
import { joinList } from '../utils/inlineText';

function worldCoverUrl(coverImage, apiBase) {
    if (!coverImage) return '';
    if (coverImage.startsWith('http') || coverImage.startsWith('data:')) {
        return coverImage;
    }
    const base = String(apiBase || '').replace(/\/$/, '');
    return `${base}${coverImage.startsWith('/') ? '' : '/'}${coverImage}`;
}

function worldCardCharacterLabel(count) {
    const n = Number(count) || 0;
    return n === 1 ? '1 character' : `${n} characters`;
}

/**
 * Full-list browse for worlds (Home shelf is a short preview).
 */
export default function WorldsBrowseModal({
    worlds = [],
    catalog = null,
    apiBase = '',
    menuDisabled = false,
    onClose,
    onPick,
}) {
    const items = useMemo(() => (Array.isArray(worlds) ? worlds : []), [worlds]);

    const filterItem = useCallback((w, q) => {
        const name = String(w.display_name || '').toLowerCase();
        const id = String(w.id || '').toLowerCase();
        return name.includes(q) || id.includes(q);
    }, []);

    const getItemKey = useCallback((w) => String(w.id || w.display_name), []);

    const renderItem = useCallback(
        (w, key) => {
            const cover = worldCoverUrl(w.cover_image, apiBase);
            const monogram = w.display_name?.substring(0, 1).toUpperCase() || '?';
            const techCount = w.technique_count ?? 0;
            const loreCount = w.lore_entry_count ?? 0;
            const prefs = loadDeployPrefs(w.id);
            const lastPlayer = deployPlayerLabel(catalog, w.id, prefs);
            return (
                <HomeCardButton
                    key={key}
                    type="button"
                    className="et-home-card et-home-card--browse et-home-card--world"
                    disabled={menuDisabled}
                    onClick={() => onPick?.(w)}
                >
                    <div className="et-home-card__body">
                        {cover ? (
                            <div className="et-home-card__img" style={{ backgroundImage: `url(${cover})` }} />
                        ) : (
                            <div className="et-home-card__monogram">{monogram}</div>
                        )}
                    </div>
                    <div className="et-home-card__info">
                        <span className="et-home-card__title">{w.display_name}</span>
                        <span className="et-home-card__meta">
                            {worldCardCharacterLabel(w.entity_count)}
                        </span>
                        {lastPlayer ? (
                            <span className="et-home-card__sub">Last as {lastPlayer}</span>
                        ) : (
                            <span className="et-home-card__sub">
                                {joinList([
                                    `${techCount} ${techCount === 1 ? 'technique' : 'techniques'}`,
                                    `${loreCount} ${loreCount === 1 ? 'lore entry' : 'lore entries'}`,
                                ])}
                            </span>
                        )}
                    </div>
                </HomeCardButton>
            );
        },
        [apiBase, catalog, menuDisabled, onPick],
    );

    return (
        <HomeBrowseModal
            title="All worlds"
            titleId="et-browse-worlds-title"
            searchPlaceholder="Search worlds…"
            searchAriaLabel="Search worlds"
            items={items}
            filterItem={filterItem}
            getItemKey={getItemKey}
            noun="world"
            emptyHint="No worlds match."
            onClose={onClose}
            renderItem={renderItem}
        />
    );
}
