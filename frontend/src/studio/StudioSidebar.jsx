import GhostButton from '../components/ui/GhostButton';
import SpringScrollList from '../components/ui/SpringScrollList';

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
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewCharacter}>
                    + New character
                </GhostButton>
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewPersona}>
                    + New persona
                </GhostButton>
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewWorld}>
                    + New world
                </GhostButton>
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewTechnique}>
                    + New technique
                </GhostButton>
                <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewTrack}>
                    + New track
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
                        <SpringScrollList axis="y" className="et-studio-nav-scroll et-studio-nav-scroll--spring">
                            <ul className="et-studio-nav-list">
                                {visibleChars.map((c) => {
                                    const k = `c:${c.world_id}:${c.char_id}`;
                                    return (
                                        <li key={k}>
                                            <GhostButton
                                                type="button"
                                                className={selectedKey === k ? 'active' : ''}
                                                onClick={() => onSelectCharacter(c.world_id, c.char_id, false)}
                                            >
                                                {c.name}
                                            </GhostButton>
                                        </li>
                                    );
                                })}
                            </ul>
                        </SpringScrollList>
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
                    <SpringScrollList axis="y" className="et-studio-nav-scroll et-studio-nav-scroll--spring">
                        <ul className="et-studio-nav-list">
                            {(worlds || []).map((w) => {
                                const k = `w:${w}`;
                                return (
                                    <li key={k}>
                                        <GhostButton
                                            type="button"
                                            className={selectedKey === k ? 'active' : ''}
                                            onClick={() => onSelectWorld(w)}
                                        >
                                            {w}
                                        </GhostButton>
                                    </li>
                                );
                            })}
                        </ul>
                    </SpringScrollList>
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
