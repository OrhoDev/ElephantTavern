import { useMemo, useState } from 'react';
import { CaretRight, Plus } from '@phosphor-icons/react';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import CustomSelect from '../components/ui/CustomSelect';
import StudioListSearch from './components/StudioListSearch';
import { StudioCharacterLead, StudioWorldLead } from './components/StudioCharacterRow';
import {
    characterScopeOptions,
    filterBySearch,
    filterStudioCharacters,
    groupStudioCharacters,
    worldDisplayName,
} from './utils/studioListFilter';

function CharacterNavButton({
    character,
    selectedKey,
    onSelectCharacter,
    showWorldMeta = true,
    apiBase = '',
}) {
    const k = `c:${character.world_id}:${character.char_id}`;
    const worlds = (character.linked_worlds || []).filter((w) => w && w !== 'standalone');
    const meta = showWorldMeta && worlds.length ? worlds.join(', ') : null;
    return (
        <li key={k}>
            <button
                type="button"
                className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                onClick={() => onSelectCharacter(character.world_id, character.char_id, false)}
                title={meta ? `${character.name}, ${character.char_id}, ${meta}` : `${character.name}, ${character.char_id}`}
            >
                <StudioCharacterLead
                    entry={character}
                    name={character.name}
                    apiBase={apiBase}
                    worldId={character.world_id}
                />
                <span className="et-studio-nav-item__text">
                    <span className="et-studio-nav-item__label">{character.name}</span>
                    {meta ? <span className="et-studio-nav-item__meta">{meta}</span> : null}
                </span>
            </button>
        </li>
    );
}

function CharacterNavList({ items, selectedKey, onSelectCharacter, showWorldMeta = true, apiBase = '' }) {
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
                    apiBase={apiBase}
                />
            ))}
        </ul>
    );
}

/** Accordion for Characters / Worlds — lists live in the sidebar. */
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
                        data-et-tour="studio-actions"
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

/**
 * Techniques / Items / Statuses / Tracks open a full library on the right —
 * not an inline sidebar list. Use a plain link row (no caret / accordion).
 */
function LibraryNavLink({
    id,
    title,
    active,
    onSelect,
    onCreate,
    createTitle,
}) {
    return (
        <div className={`et-studio-nav-section et-studio-nav-section--link${active ? ' is-active' : ''}`}>
            <div className="et-studio-nav-section__row">
                <button
                    type="button"
                    className="et-studio-nav-section__toggle et-studio-nav-section__toggle--link"
                    aria-current={active ? 'page' : undefined}
                    onClick={() => onSelect(id)}
                >
                    <span className="et-studio-nav-section__title">{title}</span>
                </button>
                {onCreate ? (
                    <button
                        type="button"
                        className="et-studio-nav-section__add"
                        data-et-tour="studio-actions"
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
        </div>
    );
}

export default function StudioSidebar({
    apiBase = '',
    section,
    onSection,
    characters,
    worlds,
    worldEntries = {},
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
    onNewBar,
    onNewTrack,
    refreshToken: _refreshToken = 0,
}) {
    const [characterSearch, setCharacterSearch] = useState('');
    const [worldSearch, setWorldSearch] = useState('');

    const scopeOptions = useMemo(
        () => characterScopeOptions(characters, worlds, worldEntries),
        [characters, worlds, worldEntries],
    );

    const filteredWorlds = useMemo(() => {
        const list = (worlds || []).filter((w) => w !== 'standalone');
        return filterBySearch(
            list.map((w) => ({
                id: w,
                name: worldDisplayName(w, worldEntries),
            })),
            worldSearch,
            ['name', 'id'],
        ).map((row) => row.id);
    }, [worlds, worldEntries, worldSearch]);

    const showGroupedCharacters = characterScope === 'all' && !characterSearch.trim();

    const characterGroups = useMemo(() => {
        if (!showGroupedCharacters) return [];
        return groupStudioCharacters(characters, worlds, worldEntries);
    }, [showGroupedCharacters, characters, worlds, worldEntries]);

    const flatCharacters = useMemo(() => {
        if (showGroupedCharacters) return [];
        return filterStudioCharacters(characters, {
            scope: characterScope,
            query: characterSearch,
        });
    }, [showGroupedCharacters, characters, characterScope, characterSearch]);

    const openSection = (id) => {
        onSection?.(id);
    };

    const onCreateCharacter = () => {
        if (characterScope === 'personas') onNewPersona?.();
        else onNewCharacter?.();
    };

    return (
        <aside className="et-studio-sidebar" data-et-tour="studio-sidebar">
            <nav className="et-studio-nav">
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
                                            apiBase={apiBase}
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
                                apiBase={apiBase}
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
                                const label = worldDisplayName(w, worldEntries);
                                const coverUrl = worldEntries?.[w]?.cover_image || '';
                                return (
                                    <li key={k}>
                                        <button
                                            type="button"
                                            className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                                            onClick={() => onSelectWorld(w)}
                                            title={label === w ? w : `${label} (${w})`}
                                        >
                                            <StudioWorldLead
                                                worldId={w}
                                                name={label}
                                                apiBase={apiBase}
                                                coverUrl={coverUrl}
                                            />
                                            <span className="et-studio-nav-item__text">
                                                <span className="et-studio-nav-item__label">{label}</span>
                                            </span>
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

                <div className="et-studio-nav-libraries" data-et-tour="studio-nav-libraries">
                <LibraryNavLink
                    id="techniques"
                    title="Techniques"
                    active={section === 'techniques'}
                    onSelect={openSection}
                    onCreate={onNewTechnique}
                    createTitle="New technique"
                />
                <LibraryNavLink
                    id="items"
                    title="Items"
                    active={section === 'items'}
                    onSelect={openSection}
                    onCreate={onNewItem}
                    createTitle="New item"
                />
                <LibraryNavLink
                    id="status"
                    title="Statuses"
                    active={section === 'status'}
                    onSelect={openSection}
                    onCreate={onNewStatus}
                    createTitle="New status effect"
                />
                <LibraryNavLink
                    id="bars"
                    title="Bars"
                    active={section === 'bars'}
                    onSelect={openSection}
                    onCreate={onNewBar}
                    createTitle="New bar"
                />
                <LibraryNavLink
                    id="tracks"
                    title="Tracks"
                    active={section === 'tracks'}
                    onSelect={openSection}
                    onCreate={onNewTrack}
                    createTitle="New track"
                />
                </div>
            </nav>
        </aside>
    );
}
