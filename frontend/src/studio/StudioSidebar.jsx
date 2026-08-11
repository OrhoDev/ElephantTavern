import { useMemo, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import CustomSelect from '../components/ui/CustomSelect';
import { Icons } from '../components/ui/Icons';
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

export default function StudioSidebar({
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
    onNewTrack,
}) {
    const [characterSearch, setCharacterSearch] = useState('');
    const [worldSearch, setWorldSearch] = useState('');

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

    return (
        <aside className="et-studio-sidebar" data-et-tour="studio-sidebar">
            <div className="et-studio-sidebar__actions" data-et-tour="studio-actions">
                <div className="et-studio-sidebar__group">
                    <span className="et-studio-sidebar__group-label">Cast</span>
                    <div className="et-studio-sidebar__group-btns et-studio-sidebar__group-btns--pair">
                        <GhostButton type="button" className="et-studio-action-chip" onClick={onNewCharacter} title="New character">
                            <Icons.Plus className="et-studio-action-chip__icon" aria-hidden />
                            <span>Character</span>
                        </GhostButton>
                        <GhostButton type="button" className="et-studio-action-chip" onClick={onNewPersona} title="New persona">
                            <Icons.Plus className="et-studio-action-chip__icon" aria-hidden />
                            <span>Persona</span>
                        </GhostButton>
                    </div>
                </div>
                <div className="et-studio-sidebar__group">
                    <span className="et-studio-sidebar__group-label">World &amp; library</span>
                    <div className="et-studio-sidebar__group-btns">
                        <GhostButton type="button" className="et-studio-action-chip" onClick={onNewWorld} title="New world">
                            <Icons.Plus className="et-studio-action-chip__icon" aria-hidden />
                            <span>World</span>
                        </GhostButton>
                        <GhostButton type="button" className="et-studio-action-chip" onClick={onNewTechnique} title="New technique">
                            <Icons.Plus className="et-studio-action-chip__icon" aria-hidden />
                            <span>Technique</span>
                        </GhostButton>
                        <GhostButton type="button" className="et-studio-action-chip" onClick={onNewItem} title="New item">
                            <Icons.Plus className="et-studio-action-chip__icon" aria-hidden />
                            <span>Item</span>
                        </GhostButton>
                        <GhostButton type="button" className="et-studio-action-chip" onClick={onNewTrack} title="New track">
                            <Icons.Plus className="et-studio-action-chip__icon" aria-hidden />
                            <span>Track</span>
                        </GhostButton>
                    </div>
                </div>
            </div>

            <nav className="et-studio-nav">
                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'characters' ? 'active' : ''}`}
                    onClick={() => onSection('characters')}
                >
                    Characters
                </button>
                {section === 'characters' ? (
                    <>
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
                    </>
                ) : null}

                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'worlds' ? 'active' : ''}`}
                    onClick={() => onSection('worlds')}
                >
                    Worlds
                </button>
                {section === 'worlds' ? (
                    <>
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
                    </>
                ) : null}

                <div className="et-studio-nav-libraries" data-et-tour="studio-nav-libraries">
                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'techniques' ? 'active' : ''}`}
                    onClick={() => onSection('techniques')}
                >
                    Techniques
                </button>

                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'items' ? 'active' : ''}`}
                    onClick={() => onSection('items')}
                >
                    Items
                </button>

                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'tracks' ? 'active' : ''}`}
                    onClick={() => onSection('tracks')}
                >
                    Tracks
                </button>
                </div>
            </nav>
        </aside>
    );
}
