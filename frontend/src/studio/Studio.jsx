import './studio.css';
import { useCallback, useEffect, useState } from 'react';
import StudioSidebar from './StudioSidebar';
import CharacterEditor from './CharacterEditor';
import WorldEditor from './WorldEditor';
import TechniqueLibrary from './TechniqueLibrary';
import TrackLibrary from './TrackLibrary';
import TechniqueModal from './components/TechniqueModal';
import TrackModal from './components/TrackModal';

export default function Studio({
    apiBase,
    forgeIntent,
    onClearForgeIntent,
    openTarget,
    onClearOpenTarget,
    /** When set and present in `worlds`, used for forge Technique/Track instead of first non-standalone. */
    preferredWorldId = null,
}) {
    const base = apiBase.replace(/\/$/, '');
    const [section, setSection] = useState('characters');
    const [selectedKey, setSelectedKey] = useState(null);
    const [charPick, setCharPick] = useState(null);
    const [worldPick, setWorldPick] = useState(null);
    const [isNewChar, setIsNewChar] = useState(false);
    const [defaultType, setDefaultType] = useState('character');
    const [characterFilter, setCharacterFilter] = useState('all');
    const [characters, setCharacters] = useState([]);
    const [worlds, setWorlds] = useState([]);
    const [dirty, setDirty] = useState(false);
    const [focusTechniquesToken, setFocusTechniquesToken] = useState(0);
    const [focusTracksToken, setFocusTracksToken] = useState(0);
    const [modalTarget, setModalTarget] = useState(null);
    const [refreshToken, setRefreshToken] = useState(0);

    const refreshLists = useCallback(async () => {
        try {
            const [cr, wr] = await Promise.all([
                fetch(`${base}/api/studio/characters`).then((r) => r.json()),
                fetch(`${base}/api/worlds`).then((r) => r.json()),
            ]);
            setCharacters(Array.isArray(cr) ? cr : []);
            let wl = Array.isArray(wr?.worlds) ? [...wr.worlds] : [];
            if (!wl.includes('standalone')) wl.unshift('standalone');
            setWorlds(wl);
        } catch {
            setCharacters([]);
            setWorlds([]);
        }
    }, [base]);

    useEffect(() => {
        refreshLists();
    }, [refreshLists]);

    useEffect(() => {
        if (!forgeIntent) return;
        if (forgeIntent === 'character') {
            setSection('characters');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:char');
            setDefaultType('character');
            setCharacterFilter('all');
        } else if (forgeIntent === 'persona') {
            setSection('characters');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:persona');
            setDefaultType('persona');
            setCharacterFilter('personas');
        } else if (forgeIntent === 'world') {
            setSection('worlds');
            setWorldPick(null);
            setSelectedKey(null);
        } else if (forgeIntent === 'technique') {
            const targetWorld =
                (preferredWorldId && worlds.includes(preferredWorldId) ? preferredWorldId : null) ||
                worlds.find((w) => w !== 'standalone') ||
                worlds[0] ||
                null;
            setSection('techniques');
            setModalTarget({ type: 'technique', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        } else if (forgeIntent === 'track') {
            const targetWorld =
                (preferredWorldId && worlds.includes(preferredWorldId) ? preferredWorldId : null) ||
                worlds.find((w) => w !== 'standalone') ||
                worlds[0] ||
                null;
            setSection('tracks');
            setModalTarget({ type: 'track', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        }
        onClearForgeIntent?.();
    }, [forgeIntent, onClearForgeIntent, worlds, preferredWorldId]);

    useEffect(() => {
        if (!openTarget) return;
        const t = openTarget;
        if (t.type === 'world' && t.worldId) {
            setSection('worlds');
            setWorldPick(t.worldId);
            setSelectedKey(`w:${t.worldId}`);
            setCharPick(null);
            setIsNewChar(false);
        } else if (t.type === 'character' && t.worldId != null && t.charId) {
            setSection('characters');
            setCharPick({ worldId: t.worldId, charId: t.charId });
            setIsNewChar(false);
            setSelectedKey(`c:${t.worldId}:${t.charId}`);
            setWorldPick(null);
            setDefaultType('character');
            setCharacterFilter('all');
        } else if (t.type === 'persona') {
            setSection('characters');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:persona');
            setDefaultType('persona');
            setCharacterFilter('personas');
        } else if (t.type === 'section' && (t.section === 'characters' || t.section === 'worlds')) {
            setSection(t.section);
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
            setIsNewChar(false);
            if (t.section === 'characters') setCharacterFilter('all');
        }
        onClearOpenTarget?.();
    }, [openTarget, onClearOpenTarget]);

    const guard = (fn) => {
        if (dirty && !window.confirm('You have unsaved changes. Leave anyway?')) return;
        setDirty(false);
        fn();
    };

    const onSelectCharacter = (worldId, charId, isNew) => {
        guard(() => {
            setSection('characters');
            setCharPick({ worldId, charId });
            setIsNewChar(isNew);
            setSelectedKey(isNew ? 'new:char' : `c:${worldId}:${charId}`);
            setWorldPick(null);
            setDefaultType('character');
        });
    };

    const onSelectWorld = (wid) => {
        guard(() => {
            setSection('worlds');
            setWorldPick(wid);
            setSelectedKey(`w:${wid}`);
            setCharPick(null);
            setIsNewChar(false);
        });
    };

    const onNewCharacter = () => onSelectCharacter('standalone', null, true);

    const onNewPersona = () =>
        guard(() => {
            setSection('characters');
            setCharacterFilter('personas');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:persona');
            setWorldPick(null);
            setDefaultType('persona');
        });

    const onNewWorld = async () => {
        const slug = window.prompt('World id (lowercase, e.g. my_world):', '');
        if (!slug || !slug.trim()) return;
        const name = window.prompt('Display name:', slug.trim()) || slug.trim();
        const res = await fetch(`${base}/api/authoring/create-world`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_slug: slug.trim().toLowerCase().replace(/\s+/g, '_'),
                display_name: name.trim(),
                system_directive: '',
                narrator_style: '',
                setting_blob: '',
                overwrite: false,
            }),
        });
        if (!res.ok) {
            alert(await res.text());
            return;
        }
        await refreshLists();
        const j = await res.json();
        onSelectWorld(j.world || slug.trim().toLowerCase());
    };

    const onNewTechnique = () => {
        const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
        setSection('techniques');
        setModalTarget({ type: 'technique', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
        setSelectedKey(null);
        setWorldPick(null);
        setCharPick(null);
    };

    const onNewTrack = () => {
        const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
        setSection('tracks');
        setModalTarget({ type: 'track', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
        setSelectedKey(null);
        setWorldPick(null);
        setCharPick(null);
    };

    let main = (
        <div className="et-studio-empty">
            <p>Select a character or world to edit.</p>
        </div>
    );

    if (section === 'characters' && charPick) {
        main = (
            <CharacterEditor
                key={`${charPick.worldId}:${charPick.charId ?? 'new'}:${isNewChar}`}
                apiBase={apiBase}
                worldId={charPick.worldId}
                charId={charPick.charId}
                isNew={isNewChar}
                allWorlds={worlds}
                allCharacters={characters}
                onDirtyChange={setDirty}
                defaultType={defaultType}
                onSaved={() => {
                    refreshLists();
                    setDefaultType('character');
                }}
            />
        );
    } else if (section === 'worlds' && worldPick) {
        main = (
            <WorldEditor
                key={worldPick}
                apiBase={apiBase}
                worldId={worldPick}
                allCharacters={characters}
                onSelectCharacter={(wid, cid) => onSelectCharacter(wid, cid, false)}
                onDirtyChange={setDirty}
                onSchemaSaved={() => refreshLists()}
                focusTechniquesToken={focusTechniquesToken}
                focusTracksToken={focusTracksToken}
            />
        );
    } else if (section === 'techniques') {
        const handleOpenParams = (type, existing = null) => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setModalTarget({ type, existing, linkContext: targetWorld ? { worldId: targetWorld } : null });
        };
        main = <TechniqueLibrary apiBase={apiBase} onOpenModal={(t, existing) => handleOpenParams(t, existing)} onRefreshToken={refreshToken} />;
    } else if (section === 'tracks') {
        const handleOpenParams = (type, existing = null) => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setModalTarget({ type, existing, linkContext: targetWorld ? { worldId: targetWorld } : null });
        };
        main = <TrackLibrary apiBase={apiBase} onOpenModal={(t, existing) => handleOpenParams(t, existing)} onRefreshToken={refreshToken} />;
    }

    return (
        <div className="et-studio">
            <StudioSidebar
                section={section}
                onSection={(s) =>
                    guard(() => {
                        setSection(s);
                        if (s === 'characters') setCharacterFilter('all');
                    })
                }
                characters={characters}
                worlds={worlds}
                characterFilter={characterFilter}
                onCharacterFilter={setCharacterFilter}
                selectedKey={selectedKey}
                onSelectCharacter={(wid, cid, isNew) => onSelectCharacter(wid, cid, isNew)}
                onSelectWorld={onSelectWorld}
                onNewCharacter={onNewCharacter}
                onNewPersona={onNewPersona}
                onNewWorld={onNewWorld}
                onNewTechnique={onNewTechnique}
                onNewTrack={onNewTrack}
            />
            <main className="et-studio-main">{main}</main>

            {modalTarget?.type === 'technique' && (
                <TechniqueModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    linkContext={modalTarget.linkContext}
                    onClose={() => setModalTarget(null)}
                    onCreated={() => setRefreshToken((n) => n + 1)}
                />
            )}
            {modalTarget?.type === 'track' && (
                <TrackModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    linkContext={modalTarget.linkContext}
                    onClose={() => setModalTarget(null)}
                    onCreated={() => setRefreshToken((n) => n + 1)}
                />
            )}
        </div>
    );
}
