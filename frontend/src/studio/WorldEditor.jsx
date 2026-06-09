import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import InteractiveItem from '../components/ui/InteractiveItem';
import NarrativeSeed from './components/NarrativeSeed';
import SchemaEditor from './components/SchemaEditor';
import EntityCombobox from '../components/ui/EntityCombobox';
import CoverUpload from './components/CoverUpload';
import CustomSelect from '../components/ui/CustomSelect';
import { Icons } from '../components/ui/Icons';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import { useNotifications } from '../context/NotificationContext';

function worldSeedFromRules(wr) {
    if (!wr || typeof wr !== 'object') return '';
    const parts = [];
    if (wr.sections && typeof wr.sections === 'object') {
        for (const v of Object.values(wr.sections)) {
            if (typeof v === 'string' && v.trim()) parts.push(v.trim());
        }
    }
    for (const [k, v] of Object.entries(wr)) {
        if (k === 'sections') continue;
        if (typeof v === 'string' && v.trim()) parts.push(`${k}:\n${v.trim()}`);
    }
    return parts.join('\n\n---\n\n');
}

function normalizeWorldSlug(raw) {
    return String(raw || '')
        .trim()
        .toLowerCase()
        .replace(/\s+/g, '_')
        .replace(/[^a-z0-9_]/g, '');
}

export default function WorldEditor({
    apiBase,
    worldId,
    isNewWorld = false,
    notify,
    onWorldCreated,
    onCancelNewWorld,
    /** After successful world folder delete (parent clears selection). */
    onWorldDeleted,
    allCharacters,
    onSelectCharacter,
    onDirtyChange,
    onSchemaSaved,
    focusTechniquesToken = 0,
    focusTracksToken = 0,
}) {
    const { confirm: modalConfirm } = useNotifications();
    const base = apiBase.replace(/\/$/, '');
    const techScrollRef = useRef(null);
    const lastTechCount = useRef(0);
    const trackScrollRef = useRef(null);
    const lastTrackCount = useRef(0);
    const [seed, setSeed] = useState('');
    const [displayName, setDisplayName] = useState('');
    const [mechanics, setMechanics] = useState(false);
    const [lore, setLore] = useState(false);
    const [schemaRows, setSchemaRows] = useState([]);
    const [techniques, setTechniques] = useState({});
    const [techniqueIds, setTechniqueIds] = useState([]);
    const [items, setItems] = useState({});
    const [itemIds, setItemIds] = useState([]);
    const [coverImage, setCoverImage] = useState('');
    const [introMessage, setIntroMessage] = useState('');
    const [analystBusy, setAnalystBusy] = useState(false);
    const [analystErr, setAnalystErr] = useState('');
    const [pendingLoreChunks, setPendingLoreChunks] = useState(null);
    const [schemaSuggest, setSchemaSuggest] = useState([]);
    const [schemaBanner, setSchemaBanner] = useState('');
    const techniquesRef = useRef(null);
    const tracksSectionRef = useRef(null);
    const [tracks, setTracks] = useState([]);
    const [trackIds, setTrackIds] = useState([]);
    const [worldCharIds, setWorldCharIds] = useState([]);
    const [worldSlugDraft, setWorldSlugDraft] = useState('');
    const [createBusy, setCreateBusy] = useState(false);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    useEffect(() => {
        if (!focusTechniquesToken) return;
        techniquesRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, [focusTechniquesToken, worldId, mechanics]);

    useEffect(() => {
        if (!focusTracksToken) return;
        tracksSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, [focusTracksToken, worldId]);

    const load = useCallback(async () => {
        if (!worldId) return;
        const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}`);
        if (!r.ok) return;
        const d = await r.json();
        setDisplayName(d.config?.world_name || worldId);
        setMechanics(d.config?.mechanics === true);
        setLore(d.config?.lore === true);
        setSchemaRows(Array.isArray(d.config?.character_schema) ? d.config.character_schema : []);
        setTechniques(d.techniques && typeof d.techniques === 'object' ? d.techniques : {});
        setSeed(worldSeedFromRules(d.world_rules));
        setTracks(Array.isArray(d.tracks) ? d.tracks : []); // Legacy tracks
        setCoverImage(d.cover_image || '');
        setIntroMessage(typeof d.world_rules?.intro_message === 'string' ? d.world_rules.intro_message : '');
        setWorldCharIds(Array.isArray(d.characters) ? d.characters : []);
        setTechniqueIds(d.technique_ids || []);
        setItems(d.items && typeof d.items === 'object' ? d.items : {});
        setItemIds(d.item_ids || []);
        setTrackIds(d.track_ids || []);
        lastTechCount.current = (d.technique_ids || []).length;
        lastTrackCount.current = (d.track_ids || []).length;
        setSchemaSuggest(d.schema_suggest || []);
    }, [base, worldId]);

    useEffect(() => {
        load();
    }, [load]);

    const pushConfig = async (m, l) => {
        if (!worldId) return;
        await fetch(`${base}/api/studio/world/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, mechanics: m, lore: l }),
        });
        onDirtyChange?.(true);
    };

    const saveSchema = async () => {
        const res = await fetch(`${base}/api/studio/world/schema`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, character_schema: schemaRows.filter((r) => r.name?.trim()) }),
        });
        if (res.ok) {
            setSchemaBanner('Schema updated. Existing characters missing new fields can be re-extracted in the Character Editor.');
            onSchemaSaved?.();
            setTimeout(() => setSchemaBanner(''), 8000);
        }
        onDirtyChange?.(true);
    };

    const saveTechniques = async () => {
        await fetch(`${base}/api/studio/world/techniques`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId, techniques }),
        });
        onDirtyChange?.(true);
    };

    useEffect(() => {
        if (techniqueIds.length > lastTechCount.current && techScrollRef.current) {
            techScrollRef.current.scrollTo({ top: techScrollRef.current.scrollHeight, behavior: 'smooth' });
        }
        lastTechCount.current = techniqueIds.length;
    }, [techniqueIds.length]);

    useEffect(() => {
        if (trackIds.length > lastTrackCount.current && trackScrollRef.current) {
            trackScrollRef.current.scrollTo({ top: trackScrollRef.current.scrollHeight, behavior: 'smooth' });
        }
        lastTrackCount.current = trackIds.length;
    }, [trackIds.length]);

    const handleLinkCharacter = async (charId) => {
        const cid = String(charId || '').trim();
        if (!cid || !worldId) return;
        try {
            const res = await fetch(`${base}/api/studio/character/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: worldId,
                    char_key: cid,
                }),
            });
            if (!res.ok) {
                const txt = await res.text();
                notify?.(txt || `Link failed (${res.status})`, 'error');
                return;
            }
            const d = await res.json();
            const label = (allCharacters || []).find((c) => c.char_id === cid)?.name || cid;
            notify?.(
                d.status === 'already_linked'
                    ? `${label} is already in this world`
                    : `Linked ${label} to ${displayName || worldId}`,
                'success',
            );
            load();
            onSchemaSaved?.();
            onDirtyChange?.(true);
        } catch (err) {
            notify?.(String(err?.message || err), 'error');
        }
    };

    const handleUnlink = async (cid) => {
        if (!confirm('Unlink character from this world? This does not delete the base character.')) return;
        try {
            const res = await fetch(`${base}/api/studio/character/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId, char_key: cid }),
            });
            if (res.ok) {
                load();
                onSchemaSaved?.(); // refresh sidebar
            }
        } catch (err) {
            console.error('Failed to unlink:', err);
        }
    };


    const runAnalyst = async () => {
        if (!worldId) return;
        setAnalystErr('');
        setAnalystBusy(true);
        try {
            const res = await fetch(`${base}/api/studio/analyst/world`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ seed, world_id: worldId }),
            });
            if (!res.ok) {
                setAnalystErr(await res.text());
                return;
            }
            const d = await res.json();
            if (Array.isArray(d.lore_chunks) && d.lore_chunks.length) setPendingLoreChunks(d.lore_chunks);
            if (Array.isArray(d.suggested_schema_fields)) setSchemaSuggest(d.suggested_schema_fields);
        } catch (e) {
            setAnalystErr(String(e));
        } finally {
            setAnalystBusy(false);
        }
    };

    const applyLoreChunks = async () => {
        if (!pendingLoreChunks?.length) return;
        await fetch(`${base}/api/studio/world/save`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                world_id: worldId,
                lore_chunks: pendingLoreChunks,
                name: displayName || undefined,
                intro_message: introMessage,
            }),
        });
        setPendingLoreChunks(null);
        load();
        onDirtyChange?.(true);
    };

    const inWorldChars = worldCharIds.map((cid) => {
        const found = (allCharacters || []).find((c) => c.char_id === cid);
        return found || { char_id: cid, name: cid };
    });

    const linkTechnique = async (technique) => {
        try {
            await fetch(`${base}/api/library/techniques/${encodeURIComponent(technique.id)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            load();
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const unlinkTechnique = async (tid) => {
        try {
            await fetch(`${base}/api/library/techniques/${encodeURIComponent(tid)}/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            load();
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const linkItem = async (item) => {
        try {
            await fetch(`${base}/api/library/items/${encodeURIComponent(item.id)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            load();
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const unlinkItem = async (iid) => {
        try {
            await fetch(`${base}/api/library/items/${encodeURIComponent(iid)}/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            load();
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const linkTrack = async (track) => {
        try {
            await fetch(`${base}/api/library/tracks/${encodeURIComponent(track.id)}/link`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            load();
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const unlinkTrack = async (tid) => {
        try {
            await fetch(`${base}/api/library/tracks/${encodeURIComponent(tid)}/unlink`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            load();
            onDirtyChange?.(true);
        } catch { /* */ }
    };

    const createWorldBundle = async () => {
        const slug = normalizeWorldSlug(worldSlugDraft);
        if (!slug) {
            notify?.('Enter a world id (letters, numbers, underscores).', 'warning');
            return;
        }
        const name = (displayName || '').trim() || slug;
        setCreateBusy(true);
        try {
            const res = await fetch(`${base}/api/authoring/create-world`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_slug: slug,
                    display_name: name,
                    system_directive: '',
                    narrator_style: '',
                    setting_blob: '',
                    overwrite: false,
                }),
            });
            const txt = await res.text();
            if (!res.ok) {
                notify?.(txt || `Create failed (${res.status})`, 'error');
                return;
            }
            let j = {};
            try {
                j = JSON.parse(txt);
            } catch {
                /* ignore */
            }
            notify?.('World created', 'success');
            onWorldCreated?.(j.world || slug);
        } catch (e) {
            notify?.(String(e), 'error');
        } finally {
            setCreateBusy(false);
        }
    };

    const handleDeleteWorld = async () => {
        if (!worldId || isNewWorld) return;
        const ok = await modalConfirm({
            title: 'Delete world',
            message: `Permanently delete "${displayName || worldId}" (${worldId})? The entire world folder and its assets will be removed. This cannot be undone.`,
            confirmText: 'Delete world',
            type: 'danger',
        });
        if (!ok) return;
        try {
            const res = await fetch(`${base}/api/studio/world/delete`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: worldId }),
            });
            const txt = await res.text();
            if (!res.ok) {
                notify?.(txt || `Delete failed (${res.status})`, 'error');
                return;
            }
            notify?.('World deleted', 'success');
            onWorldDeleted?.();
        } catch (e) {
            notify?.(String(e), 'error');
        }
    };

    const enterWorldJson = async () => {
        if (!worldId) return;
        try {
            const r = await fetch(`${base}/api/world_lore?world=${encodeURIComponent(worldId)}`);
            const d = r.ok ? await r.json() : {};
            const loreObj = {};
            (d.entries || []).forEach((e) => { if (e.id && e.body) loreObj[e.id] = e.body; });
            
            const res = await fetch(`${base}/api/convert/json-to-yaml`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ json_data: loreObj })
            });
            if (res.ok) {
                const data = await res.json();
                setJsonText(data.yaml_string);
            } else {
                setJsonText(JSON.stringify(loreObj, null, 2));
            }
        } catch {
            setJsonText('{}');
        }
        setJsonErr('');
        setJsonMode(true);
    };

    const saveWorldJson = async () => {
        if (!jsonText.trim() || !worldId) return;
        let parsed;
        try {
            const r = await fetch(`${base}/api/convert/yaml-to-json`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ yaml_string: jsonText })
            });
            if (!r.ok) throw new Error(await r.text());
            const d = await r.json();
            parsed = d.json_data;
        } catch (e) {
            setJsonErr(`Invalid YAML: ${e.message}`);
            return;
        }
        if (typeof parsed !== 'object' || Array.isArray(parsed)) {
            setJsonErr('Must be a YAML object (key → text)');
            return;
        }
        setJsonErr('');
        const chunks = Object.entries(parsed).map(([key, val]) => ({
            key,
            text: String(val || ''),
        }));
        try {
            const res = await fetch(`${base}/api/studio/world/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: worldId,
                    lore_chunks: chunks,
                    name: displayName || undefined,
                    intro_message: introMessage,
                }),
            });
            if (!res.ok) {
                setJsonErr(await res.text());
                return;
            }
            notify?.('World lore saved from JSON', 'success');
            setJsonMode(false);
            onDirtyChange?.(false);
            load();
        } catch (e) {
            setJsonErr(String(e));
        }
    };

    return (
        <div className="et-studio-editor et-studio-editor--world">
            <div className="et-studio-editor__col et-studio-editor__col--seed">
                <NarrativeSeed
                    label="World narrative seed"
                    value={seed}
                    onChange={(v) => {
                        setSeed(v);
                        onDirtyChange?.(true);
                    }}
                    onRunAnalyst={runAnalyst}
                    analystBusy={analystBusy}
                    placeholder="Paste setting lore, factions, history, magic rules… Run Analyst to structure it."
                />
                {worldId ? (
                    <section className="et-studio-section">
                        <h3 className="et-studio-h3">Characters in this world</h3>
                        <p className="et-studio-muted mb-2">
                            Link library characters into this world. The base card stays in the library; edits here create a world-specific variant.
                        </p>
                        <CustomSelect
                            className="mb-3"
                            value=""
                            placeholder="Link library character..."
                            options={(allCharacters || [])
                                .filter((c) => String(c.type || '').toLowerCase() !== 'persona')
                                .filter((c) => !worldCharIds.includes(c.char_id))
                                .map((c) => {
                                    const also = Array.isArray(c.linked_worlds) ? c.linked_worlds.filter((w) => w !== worldId) : [];
                                    const suffix = also.length ? ` · also in ${also.join(', ')}` : '';
                                    return {
                                        label: `${c.name} (library${suffix})`,
                                        value: c.char_id,
                                    };
                                })}
                            onChange={handleLinkCharacter}
                        />
                        <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                            <div className="et-studio-char-list">
                                {inWorldChars.length === 0 ? <p className="et-studio-muted">None</p> : null}
                                {inWorldChars.map((c) => (
                                    <div key={c.char_id} className="et-studio-char-list-item">
                                        <span className="et-studio-char-list-name">{c.name}</span>
                                        <div className="et-studio-row-actions">
                                            <GhostButton
                                                className="et-studio-btn--sm"
                                                onClick={() => onSelectCharacter(worldId, c.char_id)}
                                                title="Edit character"
                                            >
                                                <Icons.Edit className="w-3.5 h-3.5" />
                                            </GhostButton>
                                            <GhostButton
                                                className="et-studio-btn--sm et-studio-btn--danger"
                                                onClick={() => handleUnlink(c.char_id)}
                                                title="Unlink from world"
                                            >
                                                <Icons.X className="w-3.5 h-3.5" />
                                            </GhostButton>
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </div>
                    </section>
                ) : (
                    <section className="et-studio-section">
                        <h3 className="et-studio-h3">Characters in this world</h3>
                        <p className="et-studio-muted">After you create this world you can link characters from standalone.</p>
                    </section>
                )}
                {pendingLoreChunks?.length && worldId ? (
                    <div className="et-studio-pending">
                        <p className="et-studio-muted">{pendingLoreChunks.length} lore chunk(s) ready.</p>
                        <PrimaryButton type="button" className="et-studio-btn et-studio-btn--primary" onClick={applyLoreChunks}>
                            Write lore chunks to world.json
                        </PrimaryButton>
                    </div>
                ) : null}
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                <div className="et-studio-editor__head">
                    <h2 className="et-studio-h2">World</h2>
                    {!isNewWorld ? (
                        <div className="et-studio-editor__head-actions">
                            {worldId ? (
                                <GhostButton
                                    type="button"
                                    className={`et-studio-btn et-studio-btn--sm et-studio-json-toggle ${jsonMode ? 'active' : ''}`}
                                    onClick={jsonMode ? () => setJsonMode(false) : enterWorldJson}
                                    title={jsonMode ? 'Switch to form view' : 'Edit world config as raw YAML'}
                                >
                                    {jsonMode ? 'Form' : 'YAML'}
                                </GhostButton>
                            ) : null}
                            <div className="et-studio-editor__head-primary-actions">
                                <PrimaryButton
                                    type="button"
                                    className="et-studio-btn et-studio-btn--primary"
                                    onClick={jsonMode ? saveWorldJson : async () => {
                                        await fetch(`${base}/api/studio/world/save`, {
                                            method: 'POST',
                                            headers: { 'Content-Type': 'application/json' },
                                            body: JSON.stringify({
                                                world_id: worldId,
                                                lore_chunks: [],
                                                name: displayName || undefined,
                                                intro_message: introMessage,
                                            }),
                                        });
                                        onDirtyChange?.(false);
                                    }}
                                >
                                    {jsonMode ? 'Save lore YAML' : 'Save world meta'}
                                </PrimaryButton>
                            </div>
                        </div>
                    ) : (
                        <div className="et-studio-editor__head-actions et-studio-world-create-actions">
                            {typeof onCancelNewWorld === 'function' ? (
                                <GhostButton type="button" className="et-studio-btn" disabled={createBusy} onClick={() => onCancelNewWorld()}>
                                    Cancel
                                </GhostButton>
                            ) : null}
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--primary"
                                disabled={createBusy || !normalizeWorldSlug(worldSlugDraft)}
                                onClick={() => void createWorldBundle()}
                            >
                                {createBusy ? 'Creating…' : 'Create world'}
                            </PrimaryButton>
                        </div>
                    )}
                </div>
                {analystErr ? <div className="et-studio-banner et-studio-banner--err">{analystErr}</div> : null}
                {analystBusy ? (
                    <p className="et-studio-analyst-hint">
                        <span className="et-studio-dot" /> Analyst running…
                    </p>
                ) : null}

                {jsonMode && !isNewWorld ? (
                    <div className="et-studio-json-editor">
                        {jsonErr && <div className="et-studio-banner et-studio-banner--err">{jsonErr}</div>}
                        <textarea
                            className="et-studio-textarea et-studio-textarea--json"
                            value={jsonText}
                            onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                            rows={28}
                            spellCheck={false}
                            placeholder='{"section_key": "Lore text content..."}'
                        />
                        <p className="et-hint" style={{ marginTop: '8px' }}>
                            Keys become lore entries. Paste JSON or YAML — saved as JSON on disk.
                        </p>
                    </div>
                ) : (
                <>
                {isNewWorld ? (
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">World id</span>
                        <span className="et-studio-field__hint">Lowercase slug for files · e.g. my_story</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            placeholder="my_world"
                            value={worldSlugDraft}
                            onChange={(e) => setWorldSlugDraft(e.target.value)}
                            autoComplete="off"
                            spellCheck={false}
                        />
                        {normalizeWorldSlug(worldSlugDraft) ? (
                            <span className="et-studio-field__hint">
                                Saved as <code className="font-mono">{normalizeWorldSlug(worldSlugDraft)}</code>
                            </span>
                        ) : null}
                    </label>
                ) : null}

                <CoverUpload apiBase={apiBase} worldId={worldId} coverUrl={coverImage} onCoverSaved={(url) => setCoverImage(url)} />

                <label className="et-studio-field">
                    <span className="et-studio-field__l">Display name</span>
                    <input
                        type="text"
                        className="et-studio-input"
                        placeholder={isNewWorld ? normalizeWorldSlug(worldSlugDraft) || 'My world' : undefined}
                        value={displayName}
                        onChange={(e) => {
                            setDisplayName(e.target.value);
                            onDirtyChange?.(true);
                        }}
                        autoComplete="off"
                    />
                </label>
                {worldId ? (
                    <>
                        <section className="et-studio-section mt-3">
                    <h3 className="et-studio-h3 mb-2">Hard rules</h3>
                    <p className="et-studio-muted mb-2">
                        World ceiling constraints enforced by the Referee.
                    </p>
                    <LibraryRulesSection
                        apiBase={apiBase}
                        title="World rules"
                        scope="world"
                        scopeKey={worldId}
                    />
                </section>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Intro message</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
placeholder="Intro message..."
                        value={introMessage}
                        onChange={(e) => {
                            setIntroMessage(e.target.value);
                            onDirtyChange?.(true);
                        }}
                    />
                </label>

                <div className="et-studio-toggles">
                    <label className="et-studio-check">
                        <input
                            type="checkbox"
                            checked={mechanics}
                            onChange={(e) => {
                                const v = e.target.checked;
                                setMechanics(v);
                                pushConfig(v, lore);
                            }}
                        />
                        Mechanics layer
                    </label>
                    <label className="et-studio-check">
                        <input
                            type="checkbox"
                            checked={lore}
                            onChange={(e) => {
                                const v = e.target.checked;
                                setLore(v);
                                pushConfig(mechanics, v);
                            }}
                        />
                        Lore layer
                    </label>
                </div>

                {lore ? (
                    <>
                        {schemaBanner ? <div className="et-studio-banner et-studio-banner--warn">{schemaBanner}</div> : null}
                        {schemaSuggest.length ? (
                            <div className="et-studio-chips">
                                {schemaSuggest.map((s, i) => (
                                    <div key={`${s.name}-${i}`} className="et-studio-chip">
                                        <span>
                                            Add &apos;{s.name}&apos; ({s.type || 'text'})?
                                        </span>
                                        <GhostButton
                                            type="button"
                                            className="et-studio-chip__btn et-btn--icon"
                                            onClick={() => {
                                                setSchemaRows((rows) => [
                                                    ...rows,
                                                    {
                                                        name: s.name,
                                                        type: s.type || 'text',
                                                        values: Array.isArray(s.values) ? s.values : [],
                                                    },
                                                ]);
                                                setSchemaSuggest((x) => x.filter((_, j) => j !== i));
                                            }}
                                            title="Add field"
                                            aria-label="Add field"
                                        >
                                            <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                                        </GhostButton>
                                        <GhostButton
                                            type="button"
                                            className="et-studio-chip__x et-btn--icon"
                                            onClick={() => setSchemaSuggest((x) => x.filter((_, j) => j !== i))}
                                            title="Dismiss"
                                            aria-label="Dismiss suggestion"
                                        >
                                            <Icons.X className="et-studio-chip__icon" aria-hidden />
                                        </GhostButton>
                                    </div>
                                ))}
                            </div>
                        ) : null}
                        <SchemaEditor rows={schemaRows} onChange={(r) => { setSchemaRows(r); onDirtyChange?.(true); }} />
                        <PrimaryButton type="button" className="et-studio-btn" onClick={saveSchema}>
                            Save schema
                        </PrimaryButton>
                    </>
                ) : null}

                {mechanics ? (
                    <>
                        <div ref={techniquesRef} className="et-studio-section mt-4">
                            <h3 className="et-studio-h3 mb-2">Techniques</h3>
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/techniques"
placeholder="Search techniques..."
                                onSelect={(t) => { if (!techniqueIds.includes(t.id)) linkTechnique(t); }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'technique' }))}
                            />
                            <div ref={techScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <ul className="et-library-list mt-3">
                                    {techniqueIds.map((tid) => {
                                        const t = techniques[tid];
                                        return (
                                    <li key={tid} className="et-library-row et-library-row--sm">
                                        <div className="et-library-row__info">
                                            <div className="et-library-row__main-content">
                                                <span className="et-library-row__name">{t?.name || tid}</span>
                                                <div className="et-library-row__meta">
                                                    {(t?.tags || []).map((tag) => (
                                                        <span key={tag} className="et-library-tag">{tag}</span>
                                                    ))}
                                                </div>
                                            </div>
                                        </div>
                                        <div className="et-library-row__actions">
                                            <GhostButton
                                                type="button"
                                                className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                                onClick={() => unlinkTechnique(tid)}
                                                title="Unlink technique"
                                            >
                                                <Icons.X className="w-3.5 h-3.5" />
                                            </GhostButton>
                                        </div>
                                    </li>
                                );
                            })}
                                </ul>
                            </div>
                        </div>

                        <div className="et-studio-section mt-4">
                            <h3 className="et-studio-h3 mb-2">Items</h3>
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/items"
                                placeholder="Search items..."
                                onSelect={(it) => { if (!itemIds.includes(it.id)) linkItem(it); }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'item' }))}
                            />
                            <div className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <ul className="et-library-list mt-3">
                                    {itemIds.map((iid) => {
                                        const it = items[iid];
                                        return (
                                            <li key={iid} className="et-library-row et-library-row--sm">
                                                <div className="et-library-row__info">
                                                    {it?.image ? (
                                                        <img
                                                            src={`${base}${it.image}`}
                                                            alt=""
                                                            className="et-library-row__thumb"
                                                        />
                                                    ) : null}
                                                    <div className="et-library-row__main-content">
                                                        <span className="et-library-row__name">{it?.name || iid}</span>
                                                        <div className="et-library-row__meta">
                                                            {it?.slot && <span className="et-library-tag">{it.slot}</span>}
                                                        </div>
                                                    </div>
                                                </div>
                                                <div className="et-library-row__actions">
                                                    <GhostButton
                                                        type="button"
                                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                                        onClick={() => unlinkItem(iid)}
                                                        title="Unlink item"
                                                    >
                                                        <Icons.X className="w-3.5 h-3.5" />
                                                    </GhostButton>
                                                </div>
                                            </li>
                                        );
                                    })}
                                </ul>
                            </div>
                        </div>
            </>
        ) : null}

        <section ref={tracksSectionRef} className="et-studio-section mt-4">
            <h3 className="et-studio-h3 mb-2">Music tracks</h3>
            <EntityCombobox
                apiBase={apiBase}
                endpoint="/api/library/tracks"
placeholder="Search tracks..."
                onSelect={(t) => { if (!trackIds.includes(t.id)) linkTrack(t); }}
                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'track' }))}
            />
            <div ref={trackScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                <ul className="et-library-list mt-3">
                    {trackIds.length === 0 ? <li className="et-studio-muted">No linked tracks yet.</li> : null}
                    {trackIds.map((tid) => {
                        return (
                            <li key={tid} className="et-library-row et-library-row--sm">
                                <div className="et-library-row__info">
                                    <div className="et-library-row__main-content">
                                        <span className="et-library-row__name">{tid}</span>
                                    </div>
                                </div>
                                <div className="et-library-row__actions">
                                    <GhostButton
                                        type="button"
                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                        onClick={() => unlinkTrack(tid)}
                                        title="Unlink track"
                                    >
                                        <Icons.X className="w-3.5 h-3.5" />
                                    </GhostButton>
                                </div>
                            </li>
                        );
                    })}
                </ul>
            </div>
        </section>

                        <div className="et-studio-danger-zone">
                            <GhostButton
                                type="button"
                                className="et-studio-btn et-studio-btn--danger"
                                onClick={() => void handleDeleteWorld()}
                            >
                                Delete world
                            </GhostButton>
                            <p className="et-studio-muted et-studio-danger-zone__hint">
                                Removes the whole world directory from disk (not available for Standalone).
                            </p>
                        </div>
                    </>
                ) : (
                    <p className="et-studio-muted mt-4" style={{ maxWidth: '26rem', lineHeight: 1.45 }}>
                        Click Create world to finish. Rules, intro, mechanics, and music appear like any other world.
                    </p>
                )}
                </>
                )}
            </div>
        </div>
    );
}
