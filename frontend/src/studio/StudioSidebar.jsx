import GhostButton from '../components/ui/GhostButton';
import { Icons } from '../components/ui/Icons';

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
    onNewTrack,
    onImportCharacter,
}) {
    const sortedChars = [...(characters || [])].sort((a, b) =>
        String(b.last_modified || '').localeCompare(String(a.last_modified || '')),
    );
    const visibleChars = sortedChars.filter((c) =>
        characterFilter === 'personas' ? String(c.type || '').toLowerCase() === 'persona' : true,
    );

    return (
        <aside className="et-studio-sidebar">
            <div className="et-studio-sidebar__actions">
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewCharacter} title="New character">
                    <Icons.Plus className="w-3.5 h-3.5 mr-1" /> Character
                </GhostButton>
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewPersona} title="New persona">
                    <Icons.Plus className="w-3.5 h-3.5 mr-1" /> Persona
                </GhostButton>
                {typeof onImportCharacter === 'function' ? (
                    <GhostButton
                        type="button"
                        className="et-studio-btn et-studio-btn--sm et-studio-btn--import"
                        onClick={onImportCharacter}
                        title="Import from SillyTavern card or pasted text"
                    >
                        Import character
                    </GhostButton>
                ) : null}
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewWorld} title="New world">
                    <Icons.Plus className="w-3.5 h-3.5 mr-1" /> World
                </GhostButton>
                <div style={{ height: '1px', background: 'var(--border)', margin: '4px 0' }} />
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewTechnique} title="New technique">
                    <Icons.Plus className="w-3.5 h-3.5 mr-1" /> Technique
                </GhostButton>
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewTrack} title="New track">
                    <Icons.Plus className="w-3.5 h-3.5 mr-1" /> Track
                </GhostButton>
            </div>

            <nav className="et-studio-nav">
                <GhostButton
                    type="button"
                    className={`et-studio-nav-h ${section === 'characters' ? 'active' : ''}`}
                    onClick={() => onSection('characters')}
                >
                    CHARACTERS
                </GhostButton>
                {section === 'characters' ? (
                    <>
                        <div className="et-studio-subtabs">
                            <GhostButton
                                type="button"
                                className={`et-studio-subtab ${characterFilter === 'all' ? 'active' : ''}`}
                                onClick={() => onCharacterFilter?.('all')}
                            >
                                All characters
                            </GhostButton>
                            <GhostButton
                                type="button"
                                className={`et-studio-subtab ${characterFilter === 'personas' ? 'active' : ''}`}
                                onClick={() => onCharacterFilter?.('personas')}
                            >
                                Personas
                            </GhostButton>
                        </div>
                        <div className="et-studio-nav-scroll">
                            <ul className="et-studio-nav-list">
                                {visibleChars.map((c) => {
                                    const k = `c:${c.world_id}:${c.char_id}`;
                                    return (
                                        <li key={k}>
                                            <GhostButton
                                                type="button"
                                                className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                                                onClick={() => onSelectCharacter(c.world_id, c.char_id, false)}
                                            >
                                                {c.name}
                                            </GhostButton>
                                        </li>
                                    );
                                })}
                            </ul>
                        </div>
                    </>
                ) : null}

                <GhostButton
                    type="button"
                    className={`et-studio-nav-h ${section === 'worlds' ? 'active' : ''}`}
                    onClick={() => onSection('worlds')}
                >
                    WORLDS
                </GhostButton>
                {section === 'worlds' ? (
                    <div className="et-studio-nav-scroll">
                        <ul className="et-studio-nav-list">
                            {(worlds || []).map((w) => {
                                const k = `w:${w}`;
                                return (
                                    <li key={k}>
                                        <GhostButton
                                            type="button"
                                            className={`et-studio-nav-item ${selectedKey === k ? 'active' : ''}`}
                                            onClick={() => onSelectWorld(w)}
                                        >
                                            {w}
                                        </GhostButton>
                                    </li>
                                );
                            })}
                        </ul>
                    </div>
                ) : null}

                <GhostButton
                    type="button"
                    className={`et-studio-nav-h ${section === 'techniques' ? 'active' : ''}`}
                    onClick={() => onSection('techniques')}
                >
                    TECHNIQUES
                </GhostButton>

                <GhostButton
                    type="button"
                    className={`et-studio-nav-h ${section === 'tracks' ? 'active' : ''}`}
                    onClick={() => onSection('tracks')}
                >
                    TRACKS
                </GhostButton>
            </nav>
        </aside>
    );
}
