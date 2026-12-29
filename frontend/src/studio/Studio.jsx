import './studio.css';
import { useCallback, useEffect, useRef, useState, memo } from 'react';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { useNotifications } from '../context/NotificationContext';
import BackLink from '../components/ui/BackLink';
import StudioSidebar from './StudioSidebar';
import CharacterEditor from './CharacterEditor';
import WorldEditor from './WorldEditor';
import TechniqueLibrary from './TechniqueLibrary';
import ItemLibrary from './ItemLibrary';
import StatusLibrary from './StatusLibrary';
import BarLibrary from './BarLibrary';
import TrackLibrary from './TrackLibrary';
import QuickCharacterCreate from './components/QuickCharacterCreate';
import QuickWorldCreate from './components/QuickWorldCreate';
import TechniqueModal from './components/TechniqueModal';
import ItemModal from './components/ItemModal';
import StatusModal from './components/StatusModal';
import BarModal from './components/BarModal';
import TrackModal from './components/TrackModal';
import CharacterImportModal from './components/CharacterImportModal';
import DeploymentPanel from '../home/DeploymentPanel';
import { loadStudioLast, saveStudioLast } from './studioLast';
import { promptAndScanImportedChats } from '../utils/importMemoryScan';

let _lastFetchTime = 0;

function Studio({
    apiBase,
    forgeIntent,
    onClearForgeIntent,
    openTarget,
    onClearOpenTarget,
    /** When set and present in `worlds`, used for forge Technique/Track instead of first non-standalone. */
    preferredWorldId = null,
    initialCharacters,
    initialWorlds,
    onListsLoaded,
    catalog = { worlds: [], personas: [], resume: null },
    savedSessions = [],
    onLaunchInit,
    onCreatePersona,
    onPlayWorld,
    onDirtyChange,
}) {
    const { notify, confirm: modalConfirm } = useNotifications();
    const base = apiBase.replace(/\/$/, '');
    const [section, setSection] = useState('characters');
    const [selectedKey, setSelectedKey] = useState(null);
    const [charPick, setCharPick] = useState(null);
    const [worldPick, setWorldPick] = useState(null);
    const [isNewChar, setIsNewChar] = useState(false);
    const [defaultType, setDefaultType] = useState('character');
    const [characterScope, setCharacterScope] = useState('all');
    const [characters, setCharacters] = useState(initialCharacters || []);
    const [worlds, setWorlds] = useState(initialWorlds || []);
    const [worldEntries, setWorldEntries] = useState({});
    const [dirty, setDirty] = useState(false);
    const [focusTechniquesToken, _setFocusTechniquesToken] = useState(0);
    const [focusTracksToken, _setFocusTracksToken] = useState(0);
    const [modalTarget, setModalTarget] = useState(null);
    const [refreshToken, setRefreshToken] = useState(0);
    const narrow = useNarrowLayout();
    // Phone Studio is one column, so list and editor are separate screens rather
    // than a drawer over a workspace. True = showing the list.
    const [mobileBrowse, setMobileBrowse] = useState(true);
    const [characterImportOpen, setCharacterImportOpen] = useState(false);
    const [characterImportWorld, setCharacterImportWorld] = useState('standalone');
    const [characterDeploy, setCharacterDeploy] = useState(null);
    const [charEditorGeneration, setCharEditorGeneration] = useState(0);
    const [worldEditorGeneration, setWorldEditorGeneration] = useState(0);
    const [listsReady, setListsReady] = useState(
        Boolean((initialCharacters && initialCharacters.length) || (initialWorlds && initialWorlds.length)),
    );
    const restoredRef = useRef(false);
    const skipPersistRef = useRef(false);

    const onListsLoadedRef = useRef(onListsLoaded);
    onListsLoadedRef.current = onListsLoaded;

    const refreshLists = useCallback(async () => {
        const now = Date.now();
        if (now - _lastFetchTime < 2000) return;
        _lastFetchTime = now;
        try {
            const [cr, wr] = await Promise.all([
                fetch(`${base}/api/studio/characters`).then((r) => r.json()),
                fetch(`${base}/api/worlds`).then((r) => r.json()),
            ]);
            const newChars = Array.isArray(cr) ? cr : [];
            let wl = Array.isArray(wr?.worlds) ? [...wr.worlds] : [];
            if (!wl.includes('standalone')) wl.unshift('standalone');
            const entryMap = {};
            for (const row of (Array.isArray(wr?.entries) ? wr.entries : [])) {
                const id = String(row?.id || '').trim();
                if (!id) continue;
                entryMap[id] = {
                    id,
                    display_name: String(row?.display_name || id).trim() || id,
                    cover_image: String(row?.cover_image || '').trim(),
                };
            }
            setCharacters(newChars);
            setWorlds(wl);
            setWorldEntries(entryMap);
            setListsReady(true);
            onListsLoadedRef.current?.(newChars, wl);
        } catch {
            setCharacters([]);
            setWorlds([]);
            setWorldEntries({});
            setListsReady(true);
        }
    }, [base]);

    useEffect(() => {
        refreshLists();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => {
        if (!forgeIntent) return;
        // An explicit "create X" or deep link goes straight to the editor screen.
        setMobileBrowse(false);
        if (forgeIntent === 'character') {
            setSection('characters');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:char');
            setDefaultType('character');
            setCharacterScope('all');
        } else if (forgeIntent === 'persona') {
            setSection('characters');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:persona');
            setDefaultType('persona');
            setCharacterScope('personas');
        } else if (forgeIntent === 'world') {
            setSection('worlds');
            setWorldPick(null);
            setSelectedKey('new:world');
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
        } else if (forgeIntent === 'item') {
            const targetWorld =
                (preferredWorldId && worlds.includes(preferredWorldId) ? preferredWorldId : null) ||
                worlds.find((w) => w !== 'standalone') ||
                worlds[0] ||
                null;
            setSection('items');
            setModalTarget({ type: 'item', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        } else if (forgeIntent === 'status') {
            setSection('status');
            setModalTarget({ type: 'status', existing: null });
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
        setMobileBrowse(false);
        const t = openTarget;
        if (t.type === 'world' && t.worldId) {
            setSection('worlds');
            setWorldPick(t.worldId);
            setSelectedKey(`w:${t.worldId}`);
            setCharPick(null);
            setIsNewChar(false);
        } else if (t.type === 'character' && t.worldId != null && t.charId) {
            setSection('characters');
            const wid = String(t.worldId || 'standalone').trim().toLowerCase();
            const editingWorld = t.initialEditingWorld
                ? String(t.initialEditingWorld).trim().toLowerCase()
                : (wid !== 'standalone' ? wid : null);
            setCharPick({
                worldId: wid,
                charId: t.charId,
                initialEditingWorld: editingWorld,
                lockEditingContext: Boolean(t.lockEditingContext),
            });
            setIsNewChar(false);
            setSelectedKey(`c:${wid}:${t.charId}`);
            setWorldPick(null);
            setDefaultType('character');
            setCharacterScope('all');
        } else if (t.type === 'persona') {
            setSection('characters');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:persona');
            setDefaultType('persona');
            setCharacterScope('personas');
        } else if (t.type === 'persona_instance' && t.worldId && t.charId) {
            setSection('characters');
            setCharPick({
                worldId: 'standalone',
                charId: t.charId,
                initialEditingWorld: t.worldId,
                lockEditingContext: Boolean(t.lockEditingContext),
            });
            setIsNewChar(false);
            setSelectedKey(`c:standalone:${t.charId}:w:${t.worldId}`);
            setWorldPick(null);
            setDefaultType('persona');
            setCharacterScope('personas');
        } else if (
            t.type === 'section'
            && (t.section === 'characters'
                || t.section === 'worlds'
                || t.section === 'techniques'
                || t.section === 'items'
                || t.section === 'tracks'
                || t.section === 'status')
        ) {
            setSection(t.section);
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
            setIsNewChar(false);
            if (t.section === 'characters') setCharacterScope('all');
        } else if (t.type === 'import_character') {
            setSection('characters');
            const wid = typeof t.worldId === 'string' && t.worldId.trim() ? t.worldId.trim().toLowerCase() : 'standalone';
            setCharacterImportWorld(wid);
            setCharacterImportOpen(true);
        }
        onClearOpenTarget?.();
    }, [openTarget, onClearOpenTarget]);

    // Restore last edited entry when opening Studio cold (no forge / deep-link).
    // If nothing saved (or stale), open the first character, else the first world.
    useEffect(() => {
        if (restoredRef.current) return;
        if (forgeIntent || openTarget) {
            restoredRef.current = true;
            return;
        }
        if (!listsReady) return;

        const openFirstCatalogEntry = () => {
            const firstChar = (characters || [])[0];
            if (firstChar?.char_id) {
                const wid = String(firstChar.world_id || 'standalone').trim().toLowerCase();
                const cid = String(firstChar.char_id);
                setSection('characters');
                setCharPick({
                    worldId: wid,
                    charId: cid,
                    initialEditingWorld: wid !== 'standalone' ? wid : null,
                    lockEditingContext: false,
                });
                setIsNewChar(false);
                setSelectedKey(`c:${wid}:${cid}`);
                setWorldPick(null);
                setDefaultType('character');
                setCharacterScope('all');
                return;
            }
            const firstWorld = (worlds || []).find((w) => w && w !== 'standalone');
            if (firstWorld) {
                setSection('worlds');
                setWorldPick(firstWorld);
                setSelectedKey(`w:${firstWorld}`);
                setCharPick(null);
                setIsNewChar(false);
            }
        };

        restoredRef.current = true;
        skipPersistRef.current = true;
        const last = loadStudioLast();

        if (!last) {
            openFirstCatalogEntry();
            queueMicrotask(() => {
                skipPersistRef.current = false;
            });
            return;
        }

        const sec = last.section || 'characters';
        setSection(sec);
        if (sec === 'characters' && last.charPick?.charId) {
            const wid = String(last.charPick.worldId || 'standalone').trim().toLowerCase();
            const stillThere = (characters || []).some(
                (c) =>
                    String(c.world_id || '').toLowerCase() === wid &&
                    String(c.char_id || '') === String(last.charPick.charId),
            );
            if (!stillThere) {
                openFirstCatalogEntry();
            } else {
                setCharPick({
                    worldId: wid,
                    charId: last.charPick.charId,
                    initialEditingWorld: last.charPick.initialEditingWorld || null,
                    lockEditingContext: Boolean(last.charPick.lockEditingContext),
                });
                setIsNewChar(false);
                setSelectedKey(last.selectedKey || `c:${wid}:${last.charPick.charId}`);
                setWorldPick(null);
                setDefaultType(last.defaultType || 'character');
                setCharacterScope(last.characterScope || 'all');
            }
        } else if (sec === 'worlds' && last.worldPick) {
            const wid = String(last.worldPick);
            if (worlds.length && !worlds.includes(wid) && wid !== 'standalone') {
                openFirstCatalogEntry();
            } else {
                setWorldPick(wid);
                setSelectedKey(last.selectedKey || `w:${wid}`);
                setCharPick(null);
                setIsNewChar(false);
            }
        } else if (sec === 'techniques' || sec === 'items' || sec === 'tracks') {
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
            setIsNewChar(false);
        } else {
            openFirstCatalogEntry();
        }
        queueMicrotask(() => {
            skipPersistRef.current = false;
        });
    }, [forgeIntent, openTarget, listsReady, worlds, characters]);

    // Persist last non-draft selection.
    useEffect(() => {
        if (skipPersistRef.current) return;
        if (!restoredRef.current && !selectedKey && section === 'characters') return;
        saveStudioLast({
            section,
            selectedKey,
            charPick,
            worldPick,
            isNewChar,
            defaultType,
            characterScope,
        });
    }, [section, selectedKey, charPick, worldPick, isNewChar, defaultType, characterScope]);

    useEffect(() => {
        if (worldPick && Array.isArray(worlds) && worlds.includes(worldPick)) {
            setCharacterImportWorld(worldPick);
        }
    }, [worldPick, worlds]);

    // The shell asks before it leaves Studio; the browser asks before a reload or close.
    useEffect(() => {
        onDirtyChange?.(dirty);
        if (!dirty) return undefined;
        const ask = (e) => {
            e.preventDefault();
            e.returnValue = '';
        };
        window.addEventListener('beforeunload', ask);
        return () => {
            window.removeEventListener('beforeunload', ask);
            onDirtyChange?.(false);
        };
    }, [dirty, onDirtyChange]);

    const guard = async (fn) => {
        if (dirty) {
            const ok = await modalConfirm({
                title: 'Unsaved Changes',
                message: 'You have unsaved changes. Leave anyway?',
                confirmText: 'Leave',
                type: 'warning'
            });
            if (!ok) return;
        }
        setDirty(false);
        fn();
    };

    const onSelectCharacter = (worldId, charId, isNew, contextOpts = {}) => {
        void guard(() => {
            setMobileBrowse(false);
            setSection('characters');
            const wid = String(worldId || 'standalone').trim().toLowerCase();
            const editingWorld = contextOpts.editingWorld
                ? String(contextOpts.editingWorld).trim().toLowerCase()
                : (wid !== 'standalone' ? wid : null);
            setCharPick({
                worldId: wid,
                charId,
                initialEditingWorld: editingWorld,
                lockEditingContext: Boolean(contextOpts.lock),
            });
            setIsNewChar(isNew);
            setSelectedKey(isNew ? 'new:char' : `c:${wid}:${charId}`);
            setWorldPick(null);
            setDefaultType(contextOpts.defaultType || 'character');
        });
    };

    const onSelectWorld = (wid, { skipGuard = false } = {}) => {
        const select = () => {
            setMobileBrowse(false);
            setSection('worlds');
            setWorldPick(wid);
            setSelectedKey(`w:${wid}`);
            setCharPick(null);
            setIsNewChar(false);
        };
        if (skipGuard) {
            setDirty(false);
            select();
            return;
        }
        void guard(select);
    };

    const onNewCharacter = () => {
        void guard(() => {
            setMobileBrowse(false);
            setSection('characters');
            setCharacterScope('all');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:char');
            setWorldPick(null);
            setDefaultType('character');
            setCharEditorGeneration((n) => n + 1);
        });
    };

    const onNewPersona = () =>
        void guard(() => {
            setMobileBrowse(false);
            setSection('characters');
            setCharacterScope('personas');
            setCharPick({ worldId: 'standalone', charId: null });
            setIsNewChar(true);
            setSelectedKey('new:persona');
            setWorldPick(null);
            setDefaultType('persona');
            setCharEditorGeneration((n) => n + 1);
        });

    const onStartNewWorld = () =>
        void guard(() => {
            setMobileBrowse(false);
            setSection('worlds');
            setWorldPick(null);
            setCharPick(null);
            setIsNewChar(false);
            setSelectedKey('new:world');
            setWorldEditorGeneration((n) => n + 1);
        });

    const afterWorldCreated = async (wid) => {
        await refreshLists();
        onSelectWorld(wid, { skipGuard: true });
    };

    const onNewTechnique = () => {
        void guard(() => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setSection('techniques');
            setModalTarget({ type: 'technique', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        });
    };

    const onNewItem = () => {
        void guard(() => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setSection('items');
            setModalTarget({ type: 'item', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        });
    };

    const onNewStatus = () => {
        void guard(() => {
            setSection('status');
            setModalTarget({ type: 'status', existing: null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        });
    };

    const onNewBar = () => {
        void guard(() => {
            setSection('bars');
            setModalTarget({ type: 'bar', existing: null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        });
    };

    const openCharacterDeploy = useCallback(({ worldId, charId, charName, portrait }) => {
        const wid = String(worldId || 'standalone').trim().toLowerCase();
        const key = String(charId || '').trim().toLowerCase();
        if (!key) return;
        setCharacterDeploy({
            world_id: wid,
            char_key: key,
            name: String(charName || key).trim(),
            portrait: portrait || '',
        });
    }, []);

    const onNewTrack = () => {
        void guard(() => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setSection('tracks');
            setModalTarget({ type: 'track', existing: null, linkContext: targetWorld ? { worldId: targetWorld } : null });
            setSelectedKey(null);
            setWorldPick(null);
            setCharPick(null);
        });
    };

    useEffect(() => {
        const onForge = (e) => {
            const kind = String(e.detail || '');
            if (kind === 'technique') onNewTechnique();
            else if (kind === 'item') onNewItem();
            else if (kind === 'status') onNewStatus();
            else if (kind === 'bar') onNewBar();
            else if (kind === 'track') onNewTrack();
        };
        window.addEventListener('forge', onForge);
        return () => window.removeEventListener('forge', onForge);
    });

    let main = (
        <div className="et-studio-empty">
            <p>Select a character or world to edit.</p>
        </div>
    );

    const openSavedCharacter = (info) => {
        setIsNewChar(false);
        setDefaultType(info?.isPersona ? 'persona' : 'character');
        setCharPick({ worldId: info.worldId || 'standalone', charId: info.charId });
        setSelectedKey(`c:${info.worldId || 'standalone'}:${info.charId}`);
        setMobileBrowse(false);
        void refreshLists();
    };

    if (section === 'characters' && charPick && isNewChar) {
        main = (
            <QuickCharacterCreate
                apiBase={apiBase}
                isPersona={defaultType === 'persona'}
                onSaved={() => { void refreshLists(); }}
                onDirtyChange={setDirty}
                onTalk={(info) => {
                    openCharacterDeploy({
                        worldId: info.worldId,
                        charId: info.charId,
                        charName: info.charName,
                        portrait: info.portrait,
                    });
                }}
                onMore={(info) => void guard(() => openSavedCharacter(info))}
                onRequestImport={(preferredWorldId) => {
                    setCharacterImportWorld(preferredWorldId || 'standalone');
                    setCharacterImportOpen(true);
                }}
                onCancel={() => void guard(() => {
                    setCharPick(null);
                    setSelectedKey(null);
                    setIsNewChar(false);
                })}
            />
        );
    } else if (section === 'characters' && charPick) {
        main = (
            <CharacterEditor
                key={`${charPick.worldId}:${charPick.charId ?? 'new'}:${charPick.initialEditingWorld || ''}:${isNewChar}:${charEditorGeneration}`}
                apiBase={apiBase}
                worldId={charPick.worldId}
                charId={charPick.charId}
                isNew={isNewChar}
                allWorlds={worlds}
                allCharacters={characters}
                initialEditingWorld={charPick.initialEditingWorld}
                lockEditingContext={charPick.lockEditingContext}
                onDirtyChange={setDirty}
                defaultType={defaultType}
                onSaved={() => {
                    refreshLists();
                    setDefaultType('character');
                }}
                onRequestImport={(preferredWorldId) => {
                    const wid =
                        typeof preferredWorldId === 'string' && worlds.includes(preferredWorldId)
                            ? preferredWorldId
                            : 'standalone';
                    setCharacterImportWorld(wid);
                    setCharacterImportOpen(true);
                }}
                onDeleted={() => {
                    void refreshLists();
                    setDirty(false);
                    setCharPick(null);
                    setSelectedKey(null);
                    setIsNewChar(false);
                }}
                onOpenCharacterDeploy={openCharacterDeploy}
            />
        );
    } else if (section === 'worlds' && selectedKey === 'new:world') {
        main = (
            <QuickWorldCreate
                apiBase={apiBase}
                onDirtyChange={setDirty}
                onCreated={() => {
                    _lastFetchTime = 0;
                    void refreshLists();
                }}
                onDeploy={(info) => {
                    _lastFetchTime = 0;
                    void refreshLists().then(() => onPlayWorld?.(info.id));
                }}
                onMore={(info) => {
                    _lastFetchTime = 0;
                    void refreshLists();
                    onSelectWorld(info.id, { skipGuard: true });
                }}
                onCancel={() => void guard(() => {
                    setSelectedKey(null);
                    setWorldPick(null);
                })}
            />
        );
    } else if (section === 'worlds' && worldPick) {
        main = (
            <WorldEditor
                key={selectedKey === 'new:world' ? `world:new:${worldEditorGeneration}` : worldPick}
                apiBase={apiBase}
                worldId={selectedKey === 'new:world' ? null : worldPick}
                isNewWorld={selectedKey === 'new:world'}
                notify={notify}
                onWorldCreated={(wid) => void afterWorldCreated(wid)}
                onCancelNewWorld={() =>
                    void guard(() => {
                        setSelectedKey(null);
                        setWorldPick(null);
                    })
                }
                allCharacters={characters}
                onSelectCharacter={(wid, cid) => onSelectCharacter(wid, cid, false)}
                onDirtyChange={setDirty}
                onSchemaSaved={() => refreshLists()}
                focusTechniquesToken={focusTechniquesToken}
                focusTracksToken={focusTracksToken}
                onWorldDeleted={() => {
                    void refreshLists();
                    setDirty(false);
                    setWorldPick(null);
                    setSelectedKey(null);
                }}
                onPlayWorld={onPlayWorld}
            />
        );
    } else if (section === 'techniques') {
        const handleOpenParams = (type, existing = null) => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setModalTarget({ type, existing, linkContext: targetWorld ? { worldId: targetWorld } : null });
        };
        main = <TechniqueLibrary apiBase={apiBase} onOpenModal={(t, existing) => handleOpenParams(t, existing)} onRefreshToken={refreshToken} />;
    } else if (section === 'items') {
        const handleOpenParams = (type, existing = null) => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setModalTarget({ type, existing, linkContext: targetWorld ? { worldId: targetWorld } : null });
        };
        main = <ItemLibrary apiBase={apiBase} onOpenModal={(t, existing) => handleOpenParams(t, existing)} onRefreshToken={refreshToken} />;
    } else if (section === 'bars') {
        main = (
            <BarLibrary
                apiBase={apiBase}
                onOpenModal={(t, existing) => setModalTarget({ type: t, existing })}
                onRefreshToken={refreshToken}
            />
        );
    } else if (section === 'status') {
        main = (
            <StatusLibrary
                apiBase={apiBase}
                onOpenModal={(t, existing) => setModalTarget({ type: t, existing })}
                onRefreshToken={refreshToken}
            />
        );
    } else if (section === 'tracks') {
        const handleOpenParams = (type, existing = null) => {
            const targetWorld = worlds.find((w) => w !== 'standalone') || worlds[0] || null;
            setModalTarget({ type, existing, linkContext: targetWorld ? { worldId: targetWorld } : null });
        };
        main = <TrackLibrary apiBase={apiBase} onOpenModal={(t, existing) => handleOpenParams(t, existing)} onRefreshToken={refreshToken} />;
    }

    const showList = !narrow || mobileBrowse;
    const showMain = !narrow || !mobileBrowse;

    return (
        <div className="et-studio" data-et-tour="studio-shell">
            {showList ? (
            <StudioSidebar
                apiBase={apiBase}
                worldEntries={worldEntries}
                section={section}
                onSection={(s) =>
                    void guard(() => {
                        setSection(s);
                        if (s === 'characters') setCharacterScope('all');
                        if (s === 'techniques' || s === 'items' || s === 'status' || s === 'bars' || s === 'tracks') {
                            setMobileBrowse(false);
                            setSelectedKey(null);
                            setWorldPick(null);
                            setCharPick(null);
                        }
                    })
                }
                characters={characters}
                worlds={worlds}
                characterScope={characterScope}
                onCharacterScope={setCharacterScope}
                selectedKey={selectedKey}
                onSelectCharacter={onSelectCharacter}
                onSelectWorld={onSelectWorld}
                onNewCharacter={onNewCharacter}
                onNewPersona={onNewPersona}
                onNewWorld={onStartNewWorld}
                onNewTechnique={onNewTechnique}
                onNewItem={onNewItem}
                onNewStatus={onNewStatus}
                onNewBar={onNewBar}
                onNewTrack={onNewTrack}
                refreshToken={refreshToken}
            />
            ) : null}
            {showMain ? (
                <main className="et-studio-main" data-et-tour="studio-main">
                    {narrow ? (
                        <BackLink
                            className="et-studio-back"
                            onClick={() => void guard(() => setMobileBrowse(true))}
                        >
                            All entries
                        </BackLink>
                    ) : null}
                    {main}
                </main>
            ) : null}

            <CharacterImportModal
                apiBase={apiBase}
                open={characterImportOpen}
                onClose={() => setCharacterImportOpen(false)}
                defaultWorldId={characterImportWorld}
                worlds={worlds}
                onImported={({ worldId, charId, name }) => {
                    setCharacterImportOpen(false);
                    void refreshLists();
                    setMobileBrowse(false);
                    setSection('characters');
                    setCharPick({ worldId, charId });
                    setIsNewChar(false);
                    setSelectedKey(`c:${worldId}:${charId}`);
                    setDefaultType('character');
                    setCharacterScope('all');
                    notify(name ? `Imported ${name}` : 'Character imported', 'success');
                }}
                onImportedChat={(data) => {
                    setCharacterImportOpen(false);
                    void refreshLists();
                    const sessions = Array.isArray(data?.sessions) ? data.sessions : [];
                    const n = sessions.length;
                    notify(n === 1 ? 'Imported chat. Open it from Home.' : `Imported ${n} chats. Open them from Home.`, 'success');
                    void promptAndScanImportedChats(base, sessions, { confirm: modalConfirm, notify });
                }}
            />

            {modalTarget?.type === 'technique' && (
                <TechniqueModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    linkContext={modalTarget.linkContext}
                    allWorlds={worlds}
                    onClose={() => setModalTarget(null)}
                    onCreated={(created) => {
                        setRefreshToken((n) => n + 1);
                        const edited = Boolean(modalTarget.existing?.id) || created?.world_patch;
                        notify(edited ? 'Technique saved' : 'Technique created', 'success');
                    }}
                />
            )}
            {modalTarget?.type === 'item' && (
                <ItemModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    linkContext={modalTarget.linkContext}
                    allWorlds={worlds}
                    onClose={() => setModalTarget(null)}
                    onCreated={() => {
                        setRefreshToken((n) => n + 1);
                        notify(modalTarget.existing?.id ? 'Item saved' : 'Item created', 'success');
                    }}
                />
            )}
            {modalTarget?.type === 'bar' && (
                <BarModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    onClose={() => setModalTarget(null)}
                    onCreated={() => {
                        setRefreshToken((n) => n + 1);
                        notify(modalTarget.existing?.id ? 'Bar saved' : 'Bar created', 'success');
                    }}
                />
            )}
            {modalTarget?.type === 'status' && (
                <StatusModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    onClose={() => setModalTarget(null)}
                    onCreated={() => {
                        setRefreshToken((n) => n + 1);
                        notify(modalTarget.existing?.id ? 'Status saved' : 'Status created', 'success');
                    }}
                />
            )}
            {modalTarget?.type === 'track' && (
                <TrackModal
                    key={modalTarget.existing?.id || 'new'}
                    apiBase={apiBase}
                    existing={modalTarget.existing}
                    linkContext={modalTarget.linkContext}
                    onClose={() => setModalTarget(null)}
                    onCreated={() => {
                        setRefreshToken((n) => n + 1);
                        notify(modalTarget.existing?.id ? 'Track saved' : 'Track created', 'success');
                    }}
                />
            )}

            {characterDeploy ? (
                <DeploymentPanel
                    apiBase={apiBase}
                    mode="persona"
                    persona={characterDeploy}
                    catalog={catalog}
                    savedSessions={savedSessions}
                    onClose={() => setCharacterDeploy(null)}
                    onLaunchInit={onLaunchInit}
                    onCreatePersona={() => {
                        setCharacterDeploy(null);
                        onCreatePersona?.();
                    }}
                />
            ) : null}
        </div>
    );
}

export default memo(Studio);
