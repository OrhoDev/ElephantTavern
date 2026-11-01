import { useCallback, useMemo } from 'react';
import HomeCardButton from '../components/ui/HomeCardButton';
import HomeSessionCardShell from './HomeSessionCardMenu';
import HomeBrowseModal from './HomeBrowseModal';
import { resolvePortraitUrl } from '../utils/portraitUrl';

function catalogPersonaImageUrl(persona, apiBase) {
    if (!persona || typeof persona !== 'object') return '';
    return resolvePortraitUrl(persona.portrait, apiBase, persona.world_id || '');
}

function personaShelfWorldLabel(worldId, worlds) {
    const id = String(worldId || '').trim();
    if (!id || id === 'standalone') return 'Library';
    const match = (worlds || []).find((w) => String(w.id || '').trim() === id);
    return String(match?.display_name || id).trim() || id;
}

function isStandaloneWorld(worldId) {
    return String(worldId || '').trim().toLowerCase() === 'standalone';
}

/**
 * Shelf catalog lists the same person under a world and again under Library.
 * Browse should show one card per character, with every world in the subtitle.
 */
function dedupeBrowsePersonas(personas, worlds) {
    const byKey = new Map();
    for (const raw of personas || []) {
        if (!raw || typeof raw !== 'object') continue;
        const key = String(raw.char_key || raw.char_id || '').trim().toLowerCase();
        if (!key) continue;
        const worldId = String(raw.world_id || '').trim();
        const linked = Array.isArray(raw.linked_worlds)
            ? raw.linked_worlds.map((w) => String(w || '').trim()).filter(Boolean)
            : [];
        const worldIds = new Set([
            ...(worldId ? [worldId] : []),
            ...linked,
        ]);
        const prev = byKey.get(key);
        if (!prev) {
            byKey.set(key, { ...raw, _worldIds: [...worldIds] });
            continue;
        }
        for (const id of worldIds) prev._worldIds.push(id);
        prev._worldIds = [...new Set(prev._worldIds.filter(Boolean))];
        // Prefer a world roster row over a Library-only duplicate.
        if (isStandaloneWorld(prev.world_id) && !isStandaloneWorld(worldId)) {
            byKey.set(key, { ...raw, _worldIds: prev._worldIds });
        }
    }

    const rows = [...byKey.values()].map((p) => {
        const ids = [...new Set((p._worldIds || []).map((id) => String(id || '').trim()).filter(Boolean))];
        const labels = ids
            .map((id) => personaShelfWorldLabel(id, worlds))
            .filter(Boolean);
        const uniqueLabels = [...new Set(labels)];
        const { _worldIds, ...rest } = p;
        return {
            ...rest,
            _worldIds: ids,
            browseSubtitle: uniqueLabels.length ? uniqueLabels.join(', ') : 'Library',
        };
    });

    return rows.sort((a, b) =>
        String(a.name || a.char_key || '').localeCompare(
            String(b.name || b.char_key || ''),
            undefined,
            { sensitivity: 'base' },
        ),
    );
}

export default function CharacterBrowseModal({
    personas = [],
    worlds = [],
    apiBase,
    worldId = '',
    worldLabel = '',
    menuDisabled = false,
    onClose,
    onPick,
    onEdit,
    onDelete,
}) {
    const items = useMemo(() => {
        const rows = dedupeBrowsePersonas(personas, worlds);
        const filter = String(worldId || '').trim();
        if (!filter || filter === 'all') return rows;
        if (filter === '__none') {
            return rows.filter((p) => {
                const wid = String(p.world_id || '').trim().toLowerCase();
                return !wid || wid === 'standalone';
            });
        }
        const id = filter.toLowerCase();
        return rows.filter((p) => {
            const ids = (p._worldIds || []).map((w) => String(w || '').trim().toLowerCase());
            const wid = String(p.world_id || '').trim().toLowerCase();
            return wid === id || ids.includes(id);
        });
    }, [personas, worldId, worlds]);

    const filterItem = useCallback((p, q) => {
        const name = String(p.name || '').toLowerCase();
        const key = String(p.char_key || '').toLowerCase();
        const sub = String(p.browseSubtitle || '').toLowerCase();
        const world = String(p.world_id || '').toLowerCase();
        return name.includes(q) || key.includes(q) || sub.includes(q) || world.includes(q);
    }, []);

    const getItemKey = useCallback(
        (p) => String(p.char_key || p.char_id || p.name),
        [],
    );

    const renderItem = useCallback(
        (p, key) => {
            const portrait = catalogPersonaImageUrl(p, apiBase);
            const initials =
                p.name
                    ?.split(' ')
                    .map((n) => n[0])
                    .join('')
                    .substring(0, 2)
                    .toUpperCase() || '?';
            const menuItems = [];
            if (onEdit) {
                menuItems.push({
                    id: 'edit',
                    label: 'Edit in Studio',
                    onClick: () => onEdit(p),
                });
            }
            if (onDelete) {
                menuItems.push({
                    id: 'delete',
                    label: 'Delete',
                    onClick: () => onDelete(p),
                    danger: true,
                });
            }
            return (
                <HomeSessionCardShell
                    key={key}
                    className="et-home-session-card-wrap--browse"
                    menuDisabled={menuDisabled}
                    items={menuItems}
                >
                    <HomeCardButton
                        type="button"
                        className="et-home-card et-home-card--browse"
                        disabled={menuDisabled}
                        onClick={() => onPick(p)}
                    >
                        <div className="et-home-card__body">
                            {portrait ? (
                                <div
                                    className="et-home-card__img"
                                    style={{ backgroundImage: `url(${portrait})` }}
                                />
                            ) : (
                                <div className="et-home-card__monogram">{initials}</div>
                            )}
                        </div>
                        <div className="et-home-card__info">
                            <span className="et-home-card__title">{p.name}</span>
                            <span className="et-home-card__sub">{p.browseSubtitle}</span>
                        </div>
                    </HomeCardButton>
                </HomeSessionCardShell>
            );
        },
        [apiBase, menuDisabled, onDelete, onEdit, onPick],
    );

    return (
        <HomeBrowseModal
            title={worldLabel ? worldLabel : 'All characters'}
            titleId="et-browse-chars-title"
            searchPlaceholder="Search by name or world…"
            searchAriaLabel="Search characters"
            items={items}
            filterItem={filterItem}
            getItemKey={getItemKey}
            noun="character"
            emptyHint="No characters match."
            onClose={onClose}
            renderItem={renderItem}
        />
    );
}
