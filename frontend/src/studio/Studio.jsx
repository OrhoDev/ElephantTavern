import './studio.css';
import { useCallback, useEffect, useState } from 'react';
import StudioSidebar from './StudioSidebar';
import CharacterEditor from './CharacterEditor';
import WorldEditor from './WorldEditor';

export default function Studio({ apiBase, forgeIntent, onClearForgeIntent, openTarget, onClearOpenTarget }) {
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
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setSection('worlds');
            if (targetWorld) {
                setWorldPick(targetWorld);
                setSelectedKey(`w:${targetWorld}`);
                setFocusTechniquesToken((n) => n + 1);
            } else {
                setWorldPick(null);
                setSelectedKey(null);
            }
        }
        onClearForgeIntent?.();
    }, [forgeIntent, onClearForgeIntent, worlds]);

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
            />
        );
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
            />
            <main className="et-studio-main">{main}</main>
        </div>
    );
}
