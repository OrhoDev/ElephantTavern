import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import NarrativeSeed from './components/NarrativeSeed';
import PortraitUpload from './components/PortraitUpload';
import WorldFields from './components/WorldFields';
import RelationshipList from './components/RelationshipList';
import EntityCombobox from '../components/ui/EntityCombobox';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { Icons } from '../components/ui/Icons';
import LibraryRulesSection from '../components/library/LibraryRulesSection';
import { useNotifications } from '../context/NotificationContext';

function slugify(name) {
    return (name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_|_$/g, '') || 'character';
}

function titleCase(value) {
    return String(value || '')
        .trim()
        .split(/\s+/)
        .filter(Boolean)
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' ');
}

function splitSuggestionValues(value) {
    if (value == null) return [];
    const raw = String(value).trim();
    if (!raw) return [];
    return raw
        .split(/[\n,;|•]+|\s(?:and|&)\s/i)
        .map((x) => titleCase(x))
        .filter(Boolean);
}

function normalizeTechniqueSuggestions(items) {
    if (!Array.isArray(items)) return [];
    const out = [];
    const seen = new Set();
    for (const it of items) {
        for (const val of splitSuggestionValues(it)) {
            const key = val.toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);
            out.push(val);
        }
    }
    return out;
}

function normalizeInventorySuggestions(items) {
    if (!Array.isArray(items)) return [];
    const out = [];
    const seen = new Set();
    for (const it of items) {
        const base = typeof it === 'object' && it !== null ? (it.name || it.id || '') : it;
        for (const val of splitSuggestionValues(base)) {
            const key = val.toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);
            out.push(val);
        }
    }
    return out;
}

function stripPersistChar(c) {
    if (!c || typeof c !== 'object') return {};
    const { _base, ...rest } = c;
    return rest;
}

function emptyCharacter() {
    return {
        type: 'character',
        name: '',
        personality: '',
        speech_style: '',
        background: '',
        first_message: '',
        mes_example: '',
        portrait: '',
        world_fields: {},
        relationship_triples: [],
        base_techniques: [],
        inventory: [],
        import_source: '',
        import_review_recommended: false,
        _base: null,
    };
}

export default function CharacterEditor({
    apiBase,
    worldId,
    charId,
    isNew,
    allWorlds,
    allCharacters,
    onDirtyChange,
    onSaved,
    defaultType = 'character',
    /** Open character import modal; receives current assign-world for default target. */
    onRequestImport,
    /** Called after successful delete (selection cleared by parent). */
    onDeleted,
    /** Open the same character-DM deploy wizard used from Home. */
    onOpenCharacterDeploy,
}) {
    const base = apiBase.replace(/\/$/, '');
    const { notify, confirm: modalConfirm } = useNotifications();
    const techScrollRef = useRef(null);
    const lastTechCount = useRef(0);
    const invScrollRef = useRef(null);
    const [adHocItem, setAdHocItem] = useState('');
    const [seed, setSeed] = useState('');
    const [char, setChar] = useState(emptyCharacter);
    const [assignWorld, setAssignWorld] = useState(worldId || 'standalone');
    const [analystBusy, setAnalystBusy] = useState(false);
    const [analystBanner, setAnalystBanner] = useState('');
    const [analystErr, setAnalystErr] = useState('');
    const [saveState, setSaveState] = useState('');
    const [relSuggestions, setRelSuggestions] = useState([]);
    const [techSuggestions, setTechSuggestions] = useState([]);
    const [inventorySuggestions, setInventorySuggestions] = useState([]);
    const [baselineSnap, setBaselineSnap] = useState(null);
    const [hydrating, setHydrating] = useState(false);
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [chatBusy, setChatBusy] = useState(false);

    const isPersona = String(char.type || '').toLowerCase() === 'persona';
    const effectiveWorld = isPersona ? 'standalone' : assignWorld === 'standalone' ? 'standalone' : assignWorld;
    const [liveConfig, setLiveConfig] = useState({ mechanics: false, character_schema: [] });

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const r = await fetch(`${base}/api/world_config?world=${encodeURIComponent(effectiveWorld)}`);
                const cfg = r.ok ? await r.json() : {};
                if (!cancelled) {
                    setLiveConfig({
                        mechanics: cfg.mechanics === true,
                        character_schema: Array.isArray(cfg.character_schema) ? cfg.character_schema : [],
                    });
                }
            } catch {
                if (!cancelled) setLiveConfig({ mechanics: false, character_schema: [] });
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [base, effectiveWorld]);

    const schemaDefs = useMemo(() => {
        const mech = liveConfig.mechanics === true;
        const rows = liveConfig.character_schema || [];
        return mech && rows.length ? rows : [];
    }, [liveConfig]);

    const load = useCallback(async () => {
        if (!worldId || !charId || isNew) {
            const empty = { ...emptyCharacter(), type: defaultType === 'persona' ? 'persona' : 'character' };
            const aw = defaultType === 'persona' ? 'standalone' : worldId || 'standalone';
            setHydrating(false);
            setChar(empty);
            setAssignWorld(aw);
            setSeed('');
            setRelSuggestions([]);
            setTechSuggestions([]);
            setInventorySuggestions([]);
            setBaselineSnap(JSON.stringify({ seed: '', assignWorld: aw, char: stripPersistChar(empty) }));
            return;
        }
        setHydrating(true);
        const r = await fetch(`${base}/api/studio/character?world_id=${encodeURIComponent(worldId)}&char_id=${encodeURIComponent(charId)}`);
        if (!r.ok) {
            setHydrating(false);
            const empty = emptyCharacter();
            setChar(empty);
            setBaselineSnap(JSON.stringify({ seed: '', assignWorld: worldId, char: stripPersistChar(empty) }));
            return;
        }
        const d = await r.json();
        const c = d.character || {};
        const rels = c.state?.relationships && typeof c.state.relationships === 'object' ? c.state.relationships : {};
        const triplesFromRels = Object.entries(rels).map(([object, predicate]) => ({
            predicate: String(predicate || ''),
            object: String(object || ''),
        }));
        const next = {
            type: c.type || 'character',
            name: c.name || '',
            personality: c.personality || '',
            speech_style: c.speech_style || '',
            background: c.background || c.appearance || '',
            first_message: c.first_message || '',
            mes_example: c.mes_example || c.example_dialogue || '',
            portrait: c.portrait || '',
            world_fields: typeof c.world_fields === 'object' && c.world_fields ? c.world_fields : {},
            base_techniques: Array.isArray(c.base_techniques) ? c.base_techniques : [],
            inventory: Array.isArray(c.inventory) ? c.inventory : [],
            relationship_triples:
                Array.isArray(c.relationship_triples) && c.relationship_triples.length
                    ? c.relationship_triples.map((t) => ({ predicate: t.predicate || '', object: t.object || '' }))
                    : triplesFromRels,
            import_source: c.import_source || c.imported_from || c.meta_import_source || '',
            import_review_recommended: c.import_review_recommended === true,
            _base: c,
        };
        setChar(next);
        setRelSuggestions([]);
        setTechSuggestions([]);
        setInventorySuggestions([]);
        setAssignWorld(worldId);
        setBaselineSnap(JSON.stringify({ seed: '', assignWorld: worldId, char: stripPersistChar(next) }));
        setHydrating(false);
    }, [base, worldId, charId, isNew, defaultType]);

    useEffect(() => {
        load();
    }, [load]);

    useEffect(() => {
        setBaselineSnap(null);
        setHydrating(Boolean(worldId && charId && !isNew));
    }, [worldId, charId, isNew]);

    const currentSnap = useMemo(
        () => JSON.stringify({ seed, assignWorld, char: stripPersistChar(char) }),
        [char, seed, assignWorld],
    );

    useEffect(() => {
        if (hydrating) return;
        if (baselineSnap === null) {
            onDirtyChange?.(false);
            return;
        }
        onDirtyChange?.(currentSnap !== baselineSnap);
    }, [hydrating, currentSnap, baselineSnap, onDirtyChange]);

    const isCardPortrait = Boolean(char.portrait && (char.portrait.startsWith('http') || char.portrait.startsWith('data:')));

    const mergeAnalyst = (data) => {
        setChar((prev) => {
            const next = { ...prev };
            const keepBase = prev._base;
            const assign = (targetKey, srcKey = targetKey) => {
                const v = data?.[srcKey];
                if (v == null) return;
                next[targetKey] = typeof v === 'string' ? v : String(v);
            };
            assign('name');
            assign('personality');
            assign('speech_style', 'speaking_style');
            assign('background');
            if (data?.first_message != null) {
                next.first_message =
                    typeof data.first_message === 'string' ? data.first_message : String(data.first_message);
            }
            assign('mes_example', 'example_dialogue');

            const assignList = (targetKey, srcKey = targetKey) => {
                const raw = data?.[srcKey];
                if (!Array.isArray(raw)) return;
                next[targetKey] = raw
                    .map((x) => (typeof x === 'string' ? x.trim() : String(x || '').trim()))
                    .filter(Boolean);
            };
            assignList('goals');
            assignList('enemies');

            const wf = data.world_fields;
            if (wf && typeof wf === 'object' && !Array.isArray(wf)) {
                next.world_fields = { ...wf };
            }
            next._base = keepBase;
            return next;
        });
        const rel = data.suggested_relationships;
        setRelSuggestions(
            Array.isArray(rel)
                ? rel.map((r) => ({ predicate: r.predicate || '', object: r.object || '' }))
                : [],
        );
        setTechSuggestions(normalizeTechniqueSuggestions(data?.base_techniques));
        setInventorySuggestions(normalizeInventorySuggestions(data?.inventory));
    };

    const runAnalyst = async () => {
        setAnalystErr('');
        setAnalystBanner('');
        setAnalystBusy(true);
        try {
            const schema_fields = schemaDefs.map((s) => s.name).filter(Boolean);
            const res = await fetch(`${base}/api/studio/analyst/character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    seed,
                    world_id: effectiveWorld === 'standalone' ? null : effectiveWorld,
                    schema_fields,
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setAnalystErr(t || 'Analyst failed');
                return;
            }
            const data = await res.json();
            mergeAnalyst(data);
            setAnalystBanner('Analyst complete. Review and save.');
            setTimeout(() => setAnalystBanner(''), 5000);
        } catch (e) {
            setAnalystErr(String(e));
        } finally {
            setAnalystBusy(false);
        }
    };

    const otherNames = useMemo(() => {
        const names = (allCharacters || [])
            .filter((c) => c.world_id === effectiveWorld && c.char_id !== charId)
            .map((c) => c.name)
            .filter(Boolean);
        return [...new Set(names)];
    }, [allCharacters, effectiveWorld, charId]);

    const buildPayload = () => {
        const key = slugify(char.name);
        const appearance = (char.background || '').trim() || 'Not specified.';
        const base = char._base && typeof char._base === 'object' ? { ...char._base } : {};
        const relMap = Object.fromEntries(
            char.relationship_triples.filter((t) => t.predicate && t.object).map((t) => [t.object, t.predicate]),
        );
        const body = {
            ...base,
            type: isPersona ? 'persona' : base.type || 'character',
            name: char.name.trim(),
            appearance,
            personality: char.personality || 'Not specified.',
            speech_style: char.speech_style || 'Natural speech.',
            psychology_and_rp: char.personality || 'Not specified.',
            portrait: char.portrait || base.portrait,
            base_techniques: char.base_techniques || [],
            first_message: String(char.first_message || '').trim() || undefined,
            mes_example: char.mes_example || undefined,
            example_dialogue: char.mes_example || undefined,
            background: char.background || undefined,
            world_fields: char.world_fields && Object.keys(char.world_fields).length ? char.world_fields : base.world_fields,
            relationship_triples: char.relationship_triples.filter((t) => t.predicate && t.object),
            state: {
                ...(base.state && typeof base.state === 'object' ? base.state : {}),
                form: (base.state && base.state.form) || 'base',
                relationships: relMap,
            },
        };
        if (!body.goals) body.goals = [];
        if (!body.inventory) body.inventory = [];
        if (!body.enemies) body.enemies = [];
        if (!body.base_techniques) body.base_techniques = [];
        body.import_review_recommended = false;
        if (isPersona) {
            delete body.world_fields;
            delete body.base_techniques;
            delete body.unlocked_techniques;
            delete body.goals;
            delete body.enemies;
            delete body.inventory;
        }
        delete body._base;
        return { key, body };
    };

    useEffect(() => {
        const count = (char.base_techniques || []).length;
        if (count > lastTechCount.current && techScrollRef.current) {
            techScrollRef.current.scrollTo({
                top: techScrollRef.current.scrollHeight,
                behavior: 'smooth'
            });
        }
        lastTechCount.current = count;
    }, [char.base_techniques?.length]);

    const handleDeleteCharacter = async () => {
        if (isNew || !charId) return;
        const scopeWorld = effectiveWorld;
        const isLibrary = !scopeWorld || scopeWorld === 'standalone';
        const ok = await modalConfirm({
            title: isLibrary ? 'Delete character' : 'Remove from world',
            message: isLibrary
                ? `Permanently delete "${char.name || charId}" from the library? This cannot be undone.`
                : `Remove "${char.name || charId}" from world "${scopeWorld}" only? The library copy is unchanged; delete from Standalone to remove it entirely.`,
            confirmText: isLibrary ? 'Delete' : 'Remove',
            type: 'danger',
        });
        if (!ok) return;
        try {
            const res = await fetch(`${base}/api/studio/character/delete`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world_id: scopeWorld, char_key: charId }),
            });
            const txt = await res.text();
            if (!res.ok) {
                notify(txt || `Delete failed (${res.status})`, 'error');
                return;
            }
            notify(isLibrary ? 'Character deleted' : 'Removed from world', 'success');
            onDeleted?.();
        } catch (e) {
            notify(String(e), 'error');
        }
    };

    const persistCharacter = async () => {
        if (!char.name.trim()) return false;
        setSaveState('saving');
        try {
            const { key, body } = buildPayload();
            const saveKey = isNew ? key : charId;

            if (isNew && !isPersona && effectiveWorld !== 'standalone') {
                const libRes = await fetch(`${base}/api/studio/character/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: 'standalone',
                        char_key: saveKey,
                        character: body,
                        persist_semantic: true,
                        is_override: false,
                    }),
                });
                if (!libRes.ok) {
                    const t = await libRes.text();
                    setSaveState(`err:${t}`);
                    return false;
                }
                const linkRes = await fetch(`${base}/api/studio/character/link`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: effectiveWorld,
                        char_key: saveKey,
                    }),
                });
                if (!linkRes.ok) {
                    const t = await linkRes.text();
                    setSaveState(`err:${t}`);
                    return false;
                }
                setSaveState('ok');
                setBaselineSnap(currentSnap);
                onDirtyChange?.(false);
                onSaved?.({ worldId: effectiveWorld, charKey: saveKey, isNew: true });
                notify(`Character saved to library and linked to ${effectiveWorld}`, 'success');
                setTimeout(() => setSaveState(''), 2000);
                return true;
            }

            const res = await fetch(`${base}/api/studio/character/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: effectiveWorld,
                    char_key: saveKey,
                    character: body,
                    persist_semantic: true,
                    is_override: effectiveWorld !== 'standalone',
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setSaveState(`err:${t}`);
                return false;
            }
            setSaveState('ok');
            setBaselineSnap(currentSnap);
            onDirtyChange?.(false);
            onSaved?.({ worldId: effectiveWorld, charKey: saveKey, isNew });
            notify(
                isPersona ? 'Persona saved' : isNew ? 'Character created' : 'Character saved',
                'success',
            );
            setTimeout(() => setSaveState(''), 2000);
            return true;
        } catch (e) {
            setSaveState(`err:${e}`);
            return false;
        }
    };

    const save = async () => {
        await persistCharacter();
    };

    const isDirty = baselineSnap !== null && currentSnap !== baselineSnap;
    const canOpenCharacterDeploy = Boolean(
        onOpenCharacterDeploy && !isPersona && !isNew && charId && char.name.trim(),
    );

    const handleOpenCharacterDeploy = async () => {
        if (!canOpenCharacterDeploy || hydrating || jsonMode) return;
        setChatBusy(true);
        try {
            if (isDirty) {
                const saved = await persistCharacter();
                if (!saved) {
                    notify('Save the character before starting chat.', 'error');
                    return;
                }
            }
            onOpenCharacterDeploy({
                worldId: effectiveWorld,
                charId,
                charName: char.name,
                portrait: char.portrait,
            });
        } catch (e) {
            notify(String(e?.message || e), 'error');
        } finally {
            setChatBusy(false);
        }
    };

    const charKeyForPortrait = isNew ? slugify(char.name) || 'draft' : charId;

    const enterJsonMode = async () => {
        const { body } = buildPayload();
        try {
            const res = await fetch(`${base}/api/convert/json-to-yaml`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ json_data: body })
            });
            if (res.ok) {
                const data = await res.json();
                setJsonText(data.yaml_string);
            } else {
                setJsonText(JSON.stringify(body, null, 2));
            }
        } catch {
            setJsonText(JSON.stringify(body, null, 2));
        }
        setJsonErr('');
        setJsonMode(true);
    };

    const exitJsonMode = async () => {
        if (!jsonText.trim()) {
            setJsonMode(false);
            return;
        }
        try {
            const res = await fetch(`${base}/api/convert/yaml-to-json`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ yaml_string: jsonText })
            });
            if (!res.ok) throw new Error(await res.text());
            const data = await res.json();
            const parsed = data.json_data;
            
            setChar((prev) => ({
                ...prev,
                name: parsed.name || prev.name,
                type: parsed.type || prev.type,
                personality: parsed.personality || '',
                speech_style: parsed.speech_style || '',
                background: parsed.background || parsed.appearance || '',
                first_message: parsed.first_message || '',
                mes_example: parsed.mes_example || parsed.example_dialogue || '',
                portrait: parsed.portrait || prev.portrait,
                world_fields: parsed.world_fields || prev.world_fields,
                base_techniques: Array.isArray(parsed.base_techniques) ? parsed.base_techniques : prev.base_techniques,
                relationship_triples: Array.isArray(parsed.relationship_triples)
                    ? parsed.relationship_triples
                    : prev.relationship_triples,
                _base: prev._base,
            }));
            setJsonErr('');
            setJsonMode(false);
        } catch (e) {
            setJsonErr(`Invalid YAML: ${e.message}`);
        }
    };

    const saveFromJson = async () => {
        if (!jsonText.trim()) return;
        setJsonErr('');
        setSaveState('saving');
        try {
            const r = await fetch(`${base}/api/convert/yaml-to-json`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ yaml_string: jsonText }),
            });
            if (!r.ok) throw new Error(await r.text());
            const d = await r.json();
            const parsed = d.json_data;
            if (!parsed?.name) throw new Error('Paste must include a "name" field (JSON or YAML object).');
            const saveKey = isNew ? slugify(parsed.name) : charId;

            if (isNew && !isPersona && effectiveWorld !== 'standalone') {
                const libRes = await fetch(`${base}/api/studio/character/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: 'standalone',
                        char_key: saveKey,
                        character: parsed,
                        persist_semantic: true,
                        is_override: false,
                    }),
                });
                if (!libRes.ok) throw new Error(await libRes.text());
                const linkRes = await fetch(`${base}/api/studio/character/link`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ world_id: effectiveWorld, char_key: saveKey }),
                });
                if (!linkRes.ok) throw new Error(await linkRes.text());
            } else {
                const res = await fetch(`${base}/api/studio/character/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        world_id: effectiveWorld,
                        char_key: saveKey,
                        character: parsed,
                        persist_semantic: true,
                        is_override: effectiveWorld !== 'standalone',
                    }),
                });
                if (!res.ok) throw new Error(await res.text());
            }

            setSaveState('ok');
            setBaselineSnap(currentSnap);
            onDirtyChange?.(false);
            onSaved?.({ worldId: effectiveWorld, charKey: saveKey, isNew });
            notify(
                isPersona ? 'Persona saved' : isNew ? 'Character created' : 'Character saved',
                'success',
            );
            setTimeout(() => setSaveState(''), 2000);
        } catch (e) {
            setSaveState(`err:${e}`);
        }
    };

    return (
        <div className="et-studio-editor et-studio-editor--char">
            <div className="et-studio-editor__col et-studio-editor__col--seed">
                {effectiveWorld !== 'standalone' && (
                    <div style={{ background: 'var(--accent)', color: 'var(--accent-text)', padding: '12px', borderRadius: 'var(--radius)', marginBottom: '16px', fontSize: '12px', fontWeight: '500' }}>
                        Editing the <strong>{effectiveWorld}</strong> variant. The library base card is unchanged — link this character into other worlds from the World editor.
                    </div>
                )}
                <NarrativeSeed
                    label="Narrative seed"
                    value={seed}
                    onChange={setSeed}
                    onRunAnalyst={runAnalyst}
                    analystBusy={analystBusy}
                />
                <RelationshipList
                    subjectName={char.name}
                    triples={char.relationship_triples}
                    onChange={(triples) => setChar((c) => ({ ...c, relationship_triples: triples }))}
                    suggestionChips={relSuggestions}
                    onAddSuggestion={(s) => {
                        setChar((c) => ({
                            ...c,
                            relationship_triples: [...c.relationship_triples, { predicate: s.predicate, object: s.object }],
                        }));
                        setRelSuggestions((prev) => prev.filter((x) => x !== s));
                    }}
                    onDismissSuggestion={(i) => setRelSuggestions((prev) => prev.filter((_, j) => j !== i))}
                    otherNames={otherNames}
                />
                <section className="et-studio-section mt-4">
                    <h3 className="et-studio-h3 mb-2">Hard rules</h3>
                    <p className="et-studio-muted mb-2">
                        Structural constraints checked by the Referee each turn.
                    </p>
                    {String(char.name || '').trim() ? (
                        <LibraryRulesSection
                            apiBase={apiBase}
                            title={`Rules: ${char.name}`}
                            scope="character"
                            scopeKey={char.name}
                        />
                    ) : (
                        <p className="et-studio-muted">Set a character name to attach rules.</p>
                    )}
                </section>
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                <div className="et-studio-editor__head">
                    <h2 className="et-studio-h2">Character</h2>
                    <div className="et-studio-editor__head-actions">
                        <GhostButton
                            type="button"
                            className={`et-studio-btn et-studio-btn--sm et-studio-json-toggle ${jsonMode ? 'active' : ''}`}
                            onClick={jsonMode ? exitJsonMode : enterJsonMode}
                            title={jsonMode ? 'Switch to form view' : 'Switch to raw YAML'}
                        >
                            {jsonMode ? 'Form' : 'YAML'}
                        </GhostButton>
                        <div className="et-studio-editor__head-primary-actions">
                            {canOpenCharacterDeploy ? (
                                <button
                                    type="button"
                                    className="et-btn et-type-btn et-studio-btn et-studio-btn--primary et-studio-btn--chat"
                                    disabled={chatBusy || saveState === 'saving' || hydrating || jsonMode}
                                    onClick={() => void handleOpenCharacterDeploy()}
                                    title="Chat with this character"
                                    aria-label="Chat with this character"
                                >
                                    {chatBusy ? 'Saving…' : 'Chat'}
                                </button>
                            ) : null}
                            <PrimaryButton
                                type="button"
                                className="et-studio-btn et-studio-btn--primary"
                                disabled={jsonMode ? !jsonText.trim() : (!char.name.trim() || saveState === 'saving')}
                                onClick={jsonMode ? saveFromJson : save}
                            >
                                {saveState === 'saving' ? 'Saving…' : saveState === 'ok' ? 'Saved' : 'Save'}
                            </PrimaryButton>
                        </div>
                    </div>
                </div>
                {isPersona ? <div className="et-studio-persona-tag">Persona</div> : null}
                {(char.import_review_recommended && (char.import_source || '').trim()) ? (
                    <div className="et-studio-import-hint-banner" role="status">
                        Imported from <span className="et-studio-import-hint-strong">{char.import_source}</span>.
                        Review before use.
                        <GhostButton
                            type="button"
                            className="et-studio-import-hint-dismiss et-btn--icon"
                            onClick={() => setChar((c) => ({ ...c, import_review_recommended: false }))}
                            title="Dismiss (banner returns after reload until you save)"
                            aria-label="Dismiss import notice"
                        >
                            <Icons.X className="et-studio-chip__icon" aria-hidden />
                        </GhostButton>
                    </div>
                ) : null}
                {analystBanner ? <div className="et-studio-banner et-studio-banner--ok">{analystBanner}</div> : null}
                {analystErr ? <div className="et-studio-banner et-studio-banner--err">{analystErr}</div> : null}
                {saveState.startsWith('err') ? (
                    <div className="et-studio-banner et-studio-banner--err">{saveState.slice(4)}</div>
                ) : null}
                {analystBusy ? (
                    <p className="et-studio-analyst-hint">
                        <span className="et-studio-dot" /> Analyst running…
                    </p>
                ) : null}

                {jsonMode ? (
                    <div className="et-studio-json-editor">
                        {jsonErr && <div className="et-studio-banner et-studio-banner--err">{jsonErr}</div>}
                        <textarea
                            className="et-studio-textarea et-studio-textarea--json"
                            value={jsonText}
                            onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                            rows={28}
                            spellCheck={false}
                            placeholder="Paste character JSON or YAML here..."
                        />
                        <p className="et-hint" style={{ marginTop: '8px' }}>
                            Form parses YAML back into fields. Save writes as-is.
                        </p>
                    </div>
                ) : (
                <>
                <PortraitUpload
                    apiBase={apiBase}
                    worldId={effectiveWorld}
                    charId={charKeyForPortrait}
                    portraitUrl={char.portrait}
                    name={char.name}
                    isCardPortrait={isCardPortrait}
                    onPortraitSaved={(url) => setChar((c) => ({ ...c, portrait: url }))}
                />
                {isNew && typeof onRequestImport === 'function' ? (
                    <GhostButton
                        type="button"
                        className="et-studio-btn et-studio-char-import-follow"
                        onClick={() => onRequestImport(effectiveWorld)}
                    >
                        Import character
                    </GhostButton>
                ) : null}

                <label className="et-studio-field">
                    <span className="et-studio-field__l">Name</span>
                    <input
                        type="text"
                        className="et-studio-input"
                        value={char.name}
                        onChange={(e) => setChar((c) => ({ ...c, name: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Type</span>
                    <CustomSelect
                        value={char.type || 'character'}
                        onChange={(v) => setChar((c) => ({ ...c, type: v }))}
                        options={[
                            { label: 'character', value: 'character' },
                            { label: 'persona', value: 'persona' },
                        ]}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Personality</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={char.personality}
                        onChange={(e) => setChar((c) => ({ ...c, personality: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Speaking style</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={2}
                        value={char.speech_style}
                        onChange={(e) => setChar((c) => ({ ...c, speech_style: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Background</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={char.background}
                        onChange={(e) => setChar((c) => ({ ...c, background: e.target.value }))}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">First message</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={char.first_message}
                        onChange={(e) => setChar((c) => ({ ...c, first_message: e.target.value }))}
                    />
                    <span className="et-studio-field__hint et-hint">
                        &quot;Quotes&quot; = speech; actions are plain prose (no *asterisk* wrappers). {'{{user}}'} expands to the player&apos;s name at session start.
                    </span>
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Example dialogue</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={6}
                        value={char.mes_example}
                        placeholder={'{{char}}: *looks up* "Short line."\n{{user}}: *steps closer* "Reply."\n{{char}}: "Another line."'}
                        onChange={(e) => setChar((c) => ({ ...c, mes_example: e.target.value }))}
                    />
                    <span className="et-studio-field__hint et-hint">
                        Voice reference each turn. {'{{char}}'} / {'{{user}}'} tokens ok.
                    </span>
                </label>

                {!isPersona ? (
                    <>
                        <WorldFields
                            schemaDefs={schemaDefs}
                            values={char.world_fields}
                            onChange={(wf) => setChar((c) => ({ ...c, world_fields: wf }))}
                        />

                        <div className="et-studio-section mt-4 mb-2">
                            <h3 className="et-studio-h3 mb-2">Techniques</h3>
                            {techSuggestions.length ? (
                                <div className="et-studio-chips">
                                    {techSuggestions.map((tid, i) => (
                                        <div key={`${tid}-${i}`} className="et-studio-chip">
                                            <span>{tid}</span>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__btn et-btn--icon"
                                                onClick={() => {
                                                    setChar((c) => {
                                                        const exists = (c.base_techniques || []).some(
                                                            (x) => String(x).toLowerCase() === String(tid).toLowerCase(),
                                                        );
                                                        if (exists) return c;
                                                        return { ...c, base_techniques: [...(c.base_techniques || []), tid] };
                                                    });
                                                    setTechSuggestions((prev) => prev.filter((x) => x !== tid));
                                                }}
                                                title="Add technique"
                                                aria-label="Add technique"
                                            >
                                                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__x et-btn--icon"
                                                onClick={() => setTechSuggestions((prev) => prev.filter((x) => x !== tid))}
                                                title="Dismiss"
                                                aria-label="Dismiss suggestion"
                                            >
                                                <Icons.X className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                        </div>
                                    ))}
                                </div>
                            ) : null}
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/techniques"
                                placeholder="Search library to link technique..."
                                upwards
                                onSelect={(t) => {
                                    if (!char.base_techniques?.includes(t.id)) {
                                        setChar((c) => ({ ...c, base_techniques: [...(c.base_techniques || []), t.id] }));
                                    }
                                }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'technique' }))}
                            />
                            <div ref={techScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <ul className="et-library-list mt-3">
                                    {(char.base_techniques || []).map((tid) => (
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
                                                    onClick={() => setChar((c) => ({
                                                        ...c,
                                                        base_techniques: (c.base_techniques || []).filter(x => x !== tid)
                                                    }))}
                                                    title="Unlink technique"
                                                >
                                                    <Icons.X className="w-3.5 h-3.5" />
                                                </GhostButton>
                                            </div>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        </div>

                        <div className="et-studio-section mt-4 mb-2">
                            <h3 className="et-studio-h3 mb-2">Starting inventory</h3>
                            {inventorySuggestions.length ? (
                                <div className="et-studio-chips">
                                    {inventorySuggestions.map((item, i) => (
                                        <div key={`${item}-${i}`} className="et-studio-chip">
                                            <span>{item}</span>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__btn et-btn--icon"
                                                onClick={() => {
                                                    setChar((c) => {
                                                        const inv = c.inventory || [];
                                                        const exists = inv.some((x) => {
                                                            const label = typeof x === 'string'
                                                                ? x
                                                                : (x?.name || x?.id || '');
                                                            return String(label).toLowerCase() === String(item).toLowerCase();
                                                        });
                                                        if (exists) return c;
                                                        return { ...c, inventory: [...inv, item] };
                                                    });
                                                    setInventorySuggestions((prev) => prev.filter((x) => x !== item));
                                                }}
                                                title="Add item"
                                                aria-label="Add item"
                                            >
                                                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                            <GhostButton
                                                type="button"
                                                className="et-studio-chip__x et-btn--icon"
                                                onClick={() => setInventorySuggestions((prev) => prev.filter((x) => x !== item))}
                                                title="Dismiss"
                                                aria-label="Dismiss suggestion"
                                            >
                                                <Icons.X className="et-studio-chip__icon" aria-hidden />
                                            </GhostButton>
                                        </div>
                                    ))}
                                </div>
                            ) : null}
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/items"
                                placeholder="Search items…"
                                upwards
                                onSelect={(it) => {
                                    const inv = char.inventory || [];
                                    if (inv.some((x) => typeof x === 'object' && x?.id === it.id)) return;
                                    setChar((c) => ({
                                        ...c,
                                        inventory: [...(c.inventory || []), { id: it.id, name: it.name, qty: it.default_qty || 1 }],
                                    }));
                                }}
                                onCreatenew={() => window.dispatchEvent(new CustomEvent('forge', { detail: 'item' }))}
                            />
                            <div className="et-studio-inv-adhoc">
                                <input
                                    type="text"
                                    className="et-studio-input"
                                    value={adHocItem}
                                    placeholder="Custom item name"
                                    onChange={(e) => setAdHocItem(e.target.value)}
                                    onKeyDown={(e) => {
                                        if (e.key !== 'Enter') return;
                                        const label = adHocItem.trim();
                                        if (!label) return;
                                        setChar((c) => ({ ...c, inventory: [...(c.inventory || []), label] }));
                                        setAdHocItem('');
                                    }}
                                />
                                <GhostButton
                                    type="button"
                                    className="et-studio-btn et-studio-btn--sm"
                                    disabled={!adHocItem.trim()}
                                    onClick={() => {
                                        const label = adHocItem.trim();
                                        if (!label) return;
                                        setChar((c) => ({ ...c, inventory: [...(c.inventory || []), label] }));
                                        setAdHocItem('');
                                    }}
                                >
                                    Add
                                </GhostButton>
                            </div>
                            <div ref={invScrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--sm">
                                <ul className="et-library-list mt-3">
                                    {(char.inventory || []).map((entry, idx) => {
                                        const label = typeof entry === 'string'
                                            ? entry
                                            : (entry?.name || entry?.id || '?');
                                        const qty = typeof entry === 'object' ? (entry?.qty ?? 1) : 1;
                                        return (
                                            <li key={`${label}-${idx}`} className="et-library-row et-library-row--sm">
                                                <div className="et-library-row__info">
                                                    <span className="et-library-row__name">{label}</span>
                                                    {typeof entry === 'object' ? (
                                                        <label className="et-studio-inv-count">
                                                            <span className="et-studio-field__l">Count</span>
                                                            <input
                                                            type="number"
                                                            min={1}
                                                            className="et-studio-input et-studio-input--qty"
                                                            value={qty}
                                                            onChange={(e) => {
                                                                const q = Math.max(1, parseInt(e.target.value, 10) || 1);
                                                                setChar((c) => {
                                                                    const inv = [...(c.inventory || [])];
                                                                    inv[idx] = { ...entry, qty: q };
                                                                    return { ...c, inventory: inv };
                                                                });
                                                            }}
                                                        />
                                                        </label>
                                                    ) : null}
                                                </div>
                                                <div className="et-library-row__actions">
                                                    <GhostButton
                                                        type="button"
                                                        className="et-studio-btn et-studio-btn--sm et-studio-btn--danger"
                                                        onClick={() => setChar((c) => ({
                                                            ...c,
                                                            inventory: (c.inventory || []).filter((_, i) => i !== idx),
                                                        }))}
                                                        title="Remove"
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

                </>
                )}

                {!isNew && charId ? (
                    <div className="et-studio-danger-zone">
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--danger"
                            onClick={() => void handleDeleteCharacter()}
                        >
                            {effectiveWorld === 'standalone' ? 'Delete character' : 'Remove from world'}
                        </GhostButton>
                        <p className="et-studio-muted et-studio-danger-zone__hint">
                            {effectiveWorld === 'standalone'
                                ? 'Removes this character from the library and deletes portraits.'
                                : 'Removes this character from this world only (overrides and links).'}
                        </p>
                    </div>
                ) : null}
            </div>
        </div>
    );
}
