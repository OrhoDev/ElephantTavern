import GhostButton from '../components/ui/GhostButton';
import { Icons } from '../components/ui/Icons';
import JsonPasteImport from './components/JsonPasteImport';
import { entriesObjectFromJson, postCharactersImport } from './utils/jsonBulk';

export default function StudioSidebar({
    section,
    onSection,
    characters,
    worlds,
    characterFilter,
    onCharacterFilter,
    selectedKey,
    onSelectCharacter,
    onSelectWorld,
    onNewCharacter,
    onNewPersona,
    onNewWorld,
    onNewTechnique,
    onNewItem,
    onNewTrack,
    apiBase,
    onCharactersImported,
}) {
    const base = (apiBase || '').replace(/\/$/, '');
    const sortedChars = [...(characters || [])].sort((a, b) =>
        String(b.last_modified || '').localeCompare(String(a.last_modified || '')),
    );
    const visibleChars = sortedChars.filter((c) =>
        characterFilter === 'personas' ? String(c.type || '').toLowerCase() === 'persona' : true,
    );

    return (
        <aside className="et-studio-sidebar">
            <div className="et-studio-sidebar__actions">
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
                    {base ? (
                        <div className="et-studio-sidebar__json">
                            <JsonPasteImport
                                panelTitle="characters.json"
                                hint="Object map of char id to character data. Skips existing library entries."
                                placeholder={'{\n  "gojo": {\n    "name": "Gojo",\n    "description": "..."\n  }\n}'}
                                applyLabel="Import"
                                rows={6}
                                onApply={async (parsed) => {
                                    const entries = entriesObjectFromJson(parsed);
                                    await postCharactersImport(base, entries);
                                    onCharactersImported?.();
                                }}
                            />
                        </div>
                    ) : null}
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
                        <div className="et-studio-subtabs">
                            <button
                                type="button"
                                className={`et-studio-subtab ${characterFilter === 'all' ? 'active' : ''}`}
                                onClick={() => onCharacterFilter?.('all')}
                            >
                                All characters
                            </button>
                            <button
                                type="button"
                                className={`et-studio-subtab ${characterFilter === 'personas' ? 'active' : ''}`}
                                onClick={() => onCharacterFilter?.('personas')}
                            >
                                Personas
                            </button>
                        </div>
                        <div className="et-studio-nav-scroll">
                            <ul className="et-studio-nav-list">
                                {visibleChars.map((c) => {
                                    const k = `c:${c.world_id}:${c.char_id}`;
                                    return (
                                        <li key={k}>
                                            <button
                                                type="button"
                                                className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                                                onClick={() => onSelectCharacter(c.world_id, c.char_id, false)}
                                            >
                                                {c.name}
                                            </button>
                                        </li>
                                    );
                                })}
                            </ul>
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
                    <div className="et-studio-nav-scroll">
                        <ul className="et-studio-nav-list">
                            {(worlds || []).map((w) => {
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
                    </div>
                ) : null}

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
            </nav>
        </aside>
    );
}
