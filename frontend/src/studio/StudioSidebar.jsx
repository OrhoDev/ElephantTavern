import { useCallback, useEffect, useMemo, useState } from 'react';
import { CaretRight, Plus } from '@phosphor-icons/react';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import CustomSelect from '../components/ui/CustomSelect';
import StudioListSearch from './components/StudioListSearch';
import {
    characterScopeOptions,
    filterBySearch,
    filterStudioCharacters,
    groupStudioCharacters,
} from './utils/studioListFilter';

function CharacterNavButton({ character, selectedKey, onSelectCharacter, showWorldMeta = true }) {
    const k = `c:${character.world_id}:${character.char_id}`;
    const worlds = (character.linked_worlds || []).filter((w) => w && w !== 'standalone');
    const meta = showWorldMeta && worlds.length ? worlds.join(', ') : null;
    return (
        <li key={k}>
            <button
                type="button"
                className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                onClick={() => onSelectCharacter(character.world_id, character.char_id, false)}
                title={meta ? `${character.name} · ${character.char_id} · ${meta}` : `${character.name} · ${character.char_id}`}
            >
                <span className="et-studio-nav-item__label">{character.name}</span>
                {meta ? <span className="et-studio-nav-item__meta">{meta}</span> : null}
            </button>
        </li>
    );
}

function CharacterNavList({ items, selectedKey, onSelectCharacter, showWorldMeta = true }) {
    if (!items.length) {
        return <p className="et-studio-nav-empty">No matches.</p>;
    }
    return (
        <ul className="et-studio-nav-list">
            {items.map((c) => (
                <CharacterNavButton
                    key={`c:${c.world_id}:${c.char_id}`}
                    character={c}
                    selectedKey={selectedKey}
                    onSelectCharacter={onSelectCharacter}
                    showWorldMeta={showWorldMeta}
                />
            ))}
        </ul>
    );
}

function LibraryNavList({ items, selectedId, onSelect, emptyLabel = 'Nothing here yet.' }) {
    if (!items.length) {
        return <p className="et-studio-nav-empty">{emptyLabel}</p>;
    }
    return (
        <ul className="et-studio-nav-list">
            {items.map((row) => {
                const id = row.id;
                const label = row.name || id;
                return (
                    <li key={id}>
                        <button
                            type="button"
                            className={`et-studio-nav-item ${selectedId === id ? 'active' : ''}`}
                            onClick={() => onSelect?.(row)}
                            title={label}
                        >
                            <span className="et-studio-nav-item__label">{label}</span>
                        </button>
                    </li>
                );
            })}
        </ul>
    );
}

function NavSection({
    id,
    title,
    open,
    onToggle,
    onCreate,
    createTitle,
    children,
}) {
    // A phone list is already one vertical column: collapsing sections there only
    // adds a tap and hides content, so every section is a plain, open heading.
    const flat = useNarrowLayout();
    const isOpen = flat || open;

    return (
        <div className={`et-studio-nav-section${isOpen ? ' is-open' : ''}${flat ? ' is-flat' : ''}`}>
            <div className="et-studio-nav-section__row">
                {flat ? (
                    <h3 className="et-studio-nav-section__title">{title}</h3>
                ) : (
                <button
                    type="button"
                    className="et-studio-nav-section__toggle"
                    aria-expanded={open}
                    onClick={() => onToggle(id)}
                >
                    <CaretRight
                        size={12}
                        weight="bold"
                        className={`et-studio-nav-section__chevron${open ? ' is-open' : ''}`}
                        aria-hidden
                    />
                    <span className="et-studio-nav-section__title">{title}</span>
                </button>
                )}
                {onCreate ? (
                    <button
                        type="button"
                        className="et-studio-nav-section__add"
                        title={createTitle || `New ${title.slice(0, -1).toLowerCase()}`}
                        aria-label={createTitle || `New ${title.slice(0, -1).toLowerCase()}`}
                        onClick={(e) => {
                            e.stopPropagation();
                            onCreate();
                        }}
                    >
                        <Plus size={14} weight="bold" aria-hidden />
                    </button>
                ) : null}
            </div>
            <div className="et-studio-nav-section__body" aria-hidden={!isOpen}>
                <div className="et-studio-nav-section__body-inner">
                    <div className="et-studio-nav-section__panel">
                        {children}
                    </div>
                </div>
            </div>
        </div>
    );
}

export default function StudioSidebar({
    apiBase,
    section,
    onSection,
    characters,
    worlds,
    characterScope,
    onCharacterScope,
    selectedKey,
    onSelectCharacter,
    onSelectWorld,
    onNewCharacter,
    onNewPersona,
    onNewWorld,
    onNewTechnique,
    onNewItem,
    onNewStatus,
    onNewTrack,
    onOpenLibraryItem,
    refreshToken = 0,
}) {
    const base = String(apiBase || '').replace(/\/$/, '');
    const [characterSearch, setCharacterSearch] = useState('');
    const [worldSearch, setWorldSearch] = useState('');
    // One query per library section: on a phone every section is open at once, so a
    // single shared box would filter all four lists from one keystroke.
    const [techniqueSearch, setTechniqueSearch] = useState('');
    const [itemSearch, setItemSearch] = useState('');
    const [statusSearch, setStatusSearch] = useState('');
    const [trackSearch, setTrackSearch] = useState('');
    const [techniques, setTechniques] = useState([]);
    const [items, setItems] = useState([]);
    const [statuses, setStatuses] = useState([]);
    const [tracks, setTracks] = useState([]);

    const loadLibraries = useCallback(async () => {
        if (!base) return;
        try {
            const [tr, ir, sr, kr] = await Promise.all([
                fetch(`${base}/api/library/techniques`).then((r) => (r.ok ? r.json() : [])),
                fetch(`${base}/api/library/items`).then((r) => (r.ok ? r.json() : [])),
                fetch(`${base}/api/library/status`).then((r) => (r.ok ? r.json() : [])),
                fetch(`${base}/api/library/tracks`).then((r) => (r.ok ? r.json() : [])),
            ]);
            setTechniques(Array.isArray(tr) ? tr : []);
            setItems(Array.isArray(ir) ? ir : []);
            setStatuses(Array.isArray(sr) ? sr : []);
            setTracks(Array.isArray(kr) ? kr : []);
        } catch {
            /* keep last good lists */
        }
    }, [base]);

    useEffect(() => {
        void loadLibraries();
    }, [loadLibraries, refreshToken]);

    useEffect(() => {
        setTechniqueSearch('');
        setItemSearch('');
        setStatusSearch('');
        setTrackSearch('');
    }, [section]);

    const scopeOptions = useMemo(
        () => characterScopeOptions(characters, worlds),
        [characters, worlds],
    );

    const filteredWorlds = useMemo(() => {
        const list = (worlds || []).filter((w) => w !== 'standalone');
        return filterBySearch(
            list.map((w) => ({ id: w, name: w })),
            worldSearch,
            ['name', 'id'],
        ).map((row) => row.id);
    }, [worlds, worldSearch]);

    const showGroupedCharacters = characterScope === 'all' && !characterSearch.trim();

    const characterGroups = useMemo(() => {
        if (!showGroupedCharacters) return [];
        return groupStudioCharacters(characters, worlds);
    }, [showGroupedCharacters, characters, worlds]);

    const flatCharacters = useMemo(() => {
        if (showGroupedCharacters) return [];
        return filterStudioCharacters(characters, {
            scope: characterScope,
            query: characterSearch,
        });
    }, [showGroupedCharacters, characters, characterScope, characterSearch]);

    const filteredTechniques = useMemo(
        () => filterBySearch(techniques, techniqueSearch, ['name', 'id']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        ),
        [techniques, techniqueSearch],
    );
    const filteredItems = useMemo(
        () => filterBySearch(items, itemSearch, ['name', 'id']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        ),
        [items, itemSearch],
    );
    const filteredStatuses = useMemo(
        () => filterBySearch(statuses, statusSearch, ['name', 'id']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        ),
        [statuses, statusSearch],
    );
    const filteredTracks = useMemo(
        () => filterBySearch(tracks, trackSearch, ['name', 'id']).sort((a, b) =>
            String(a.name || a.id || '').localeCompare(String(b.name || b.id || '')),
        ),
        [tracks, trackSearch],
    );

    const openSection = (id) => {
        onSection?.(id);
    };

    const onCreateCharacter = () => {
        if (characterScope === 'personas') onNewPersona?.();
        else onNewCharacter?.();
    };

    const selectedLibId = selectedKey?.startsWith('lib:') ? selectedKey.slice(4) : null;

    return (
        <aside className="et-studio-sidebar" data-et-tour="studio-sidebar">
            <nav className="et-studio-nav" data-et-tour="studio-actions">
                <NavSection
                    id="characters"
                    title="Characters"
                    open={section === 'characters'}
                    onToggle={openSection}
                    onCreate={onCreateCharacter}
                    createTitle={characterScope === 'personas' ? 'Persona' : 'Character'}
                >
                    <div className="et-studio-sidebar-filters" data-et-tour="studio-char-filters">
                        <StudioListSearch
                            value={characterSearch}
                            onChange={setCharacterSearch}
                            placeholder="Search characters…"
                            aria-label="Search characters"
                        />
                        <CustomSelect
                            className="et-studio-sidebar-filters__scope"
                            value={characterScope}
                            onChange={onCharacterScope}
                            options={scopeOptions}
                            placeholder="Filter by world"
                            searchable={scopeOptions.length > 4}
                            sortOptions
                            searchPlaceholder="Search worlds…"
                        />
                    </div>
                    <div className="et-studio-nav-scroll">
                        {showGroupedCharacters ? (
                            characterGroups.length ? (
                                characterGroups.map((group) => (
                                    <div key={group.id} className="et-studio-nav-group">
                                        <div className="et-studio-nav-group__head">
                                            <span className="et-studio-nav-group__label">{group.label}</span>
                                            <span className="et-studio-nav-group__count">{group.items.length}</span>
                                        </div>
                                        <CharacterNavList
                                            items={group.items}
                                            selectedKey={selectedKey}
                                            onSelectCharacter={onSelectCharacter}
                                            showWorldMeta={false}
                                        />
                                    </div>
                                ))
                            ) : (
                                <p className="et-studio-nav-empty">No characters yet.</p>
                            )
                        ) : (
                            <CharacterNavList
                                items={flatCharacters}
                                selectedKey={selectedKey}
                                onSelectCharacter={onSelectCharacter}
                                showWorldMeta={characterScope === 'all' || characterScope === 'unlinked'}
                            />
                        )}
                    </div>
                </NavSection>

                <NavSection
                    id="worlds"
                    title="Worlds"
                    open={section === 'worlds'}
                    onToggle={openSection}
                    onCreate={onNewWorld}
                    createTitle="New world"
                >
                    <div className="et-studio-sidebar-filters">
                        <StudioListSearch
                            value={worldSearch}
                            onChange={setWorldSearch}
                            placeholder="Search worlds…"
                            aria-label="Search worlds"
                        />
                    </div>
                    <div className="et-studio-nav-scroll">
                        <ul className="et-studio-nav-list">
                            {filteredWorlds.map((w) => {
                                const k = `w:${w}`;
                                return (
                                    <li key={k}>
                                        <button
                                            type="button"
                                            className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                                            onClick={() => onSelectWorld(w)}
                                        >
                                            {w}
                                        </button>
                                    </li>
                                );
                            })}
                        </ul>
                        {!filteredWorlds.length ? (
                            <p className="et-studio-nav-empty">No matches.</p>
                        ) : null}
                    </div>
                </NavSection>

                <NavSection
                    id="techniques"
                    title="Techniques"
                    open={section === 'techniques'}
                    onToggle={openSection}
                    onCreate={onNewTechnique}
                    createTitle="New technique"
                >
                    <div className="et-studio-sidebar-filters">
                        <StudioListSearch
                            value={techniqueSearch}
                            onChange={setTechniqueSearch}
                            placeholder="Search techniques…"
                            aria-label="Search techniques"
                        />
                    </div>
                    <div className="et-studio-nav-scroll">
                        <LibraryNavList
                            items={filteredTechniques}
                            selectedId={selectedLibId}
                            onSelect={(row) => onOpenLibraryItem?.('technique', row)}
                            emptyLabel="No techniques yet."
                        />
                    </div>
                </NavSection>

                <NavSection
                    id="items"
                    title="Items"
                    open={section === 'items'}
                    onToggle={openSection}
                    onCreate={onNewItem}
                    createTitle="New item"
                >
                    <div className="et-studio-sidebar-filters">
                        <StudioListSearch
                            value={itemSearch}
                            onChange={setItemSearch}
                            placeholder="Search items…"
                            aria-label="Search items"
                        />
                    </div>
                    <div className="et-studio-nav-scroll">
                        <LibraryNavList
                            items={filteredItems}
                            selectedId={selectedLibId}
                            onSelect={(row) => onOpenLibraryItem?.('item', row)}
                            emptyLabel="No items yet."
                        />
                    </div>
                </NavSection>

                <NavSection
                    id="status"
                    title="Statuses"
                    open={section === 'status'}
                    onToggle={openSection}
                    onCreate={onNewStatus}
                    createTitle="New status effect"
                >
                    <div className="et-studio-sidebar-filters">
                        <StudioListSearch
                            value={statusSearch}
                            onChange={setStatusSearch}
                            placeholder="Search statuses…"
                            aria-label="Search statuses"
                        />
                    </div>
                    <div className="et-studio-nav-scroll">
                        <LibraryNavList
                            items={filteredStatuses}
                            selectedId={selectedLibId}
                            onSelect={(row) => onOpenLibraryItem?.('status', row)}
                            emptyLabel="No status effects yet."
                        />
                    </div>
                </NavSection>

                <NavSection
                    id="tracks"
                    title="Tracks"
                    open={section === 'tracks'}
                    onToggle={openSection}
                    onCreate={onNewTrack}
                    createTitle="New track"
                >
                    <div className="et-studio-sidebar-filters">
                        <StudioListSearch
                            value={trackSearch}
                            onChange={setTrackSearch}
                            placeholder="Search tracks…"
                            aria-label="Search tracks"
                        />
                    </div>
                    <div className="et-studio-nav-scroll">
                        <LibraryNavList
                            items={filteredTracks}
                            selectedId={selectedLibId}
                            onSelect={(row) => onOpenLibraryItem?.('track', row)}
                            emptyLabel="No tracks yet."
                        />
                    </div>
                </NavSection>
            </nav>
        </aside>
    );
}
