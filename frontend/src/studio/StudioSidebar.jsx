export default function StudioSidebar({
    section,
    onSection,
    characters,
    worlds,
    selectedKey,
    onSelectCharacter,
    onSelectWorld,
    onNewCharacter,
    onNewWorld,
}) {
    const sortedChars = [...(characters || [])].sort((a, b) =>
        String(b.last_modified || '').localeCompare(String(a.last_modified || '')),
    );

    return (
        <aside className="et-studio-sidebar">
            <div className="et-studio-sidebar__actions">
                <button type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewCharacter}>
                    + New character
                </button>
                <button type="button" className="et-studio-btn et-studio-btn--sm" onClick={onNewWorld}>
                    + New world
                </button>
            </div>

            <nav className="et-studio-nav" aria-label="Studio">
                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'characters' ? 'active' : ''}`}
                    onClick={() => onSection('characters')}
                >
                    CHARACTERS
                </button>
                {section === 'characters' ? (
                    <div className="et-studio-nav-scroll">
                        <ul className="et-studio-nav-list">
                            {sortedChars.map((c) => {
                                const k = `c:${c.world_id}:${c.char_id}`;
                                return (
                                    <li key={k}>
                                        <button
                                            type="button"
                                            className={selectedKey === k ? 'active' : ''}
                                            onClick={() => onSelectCharacter(c.world_id, c.char_id, false)}
                                        >
                                            {c.name}
                                        </button>
                                    </li>
                                );
                            })}
                        </ul>
                    </div>
                ) : null}

                <button
                    type="button"
                    className={`et-studio-nav-h ${section === 'worlds' ? 'active' : ''}`}
                    onClick={() => onSection('worlds')}
                >
                    WORLDS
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
                                            className={selectedKey === k ? 'active' : ''}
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
            </nav>
        </aside>
    );
}
