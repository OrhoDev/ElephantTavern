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

function slugify(name) {
    return (name || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_|_$/g, '') || 'character';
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
}) {
    const base = apiBase.replace(/\/$/, '');
    const techScrollRef = useRef(null);
    const lastTechCount = useRef(0);
    const [seed, setSeed] = useState('');
    const [char, setChar] = useState(emptyCharacter);
    const [assignWorld, setAssignWorld] = useState(worldId || 'standalone');
    const [analystBusy, setAnalystBusy] = useState(false);
    const [analystBanner, setAnalystBanner] = useState('');
    const [analystErr, setAnalystErr] = useState('');
    const [saveState, setSaveState] = useState('');
    const [relSuggestions, setRelSuggestions] = useState([]);
    const [baselineSnap, setBaselineSnap] = useState(null);
    const [hydrating, setHydrating] = useState(false);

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
            relationship_triples:
                Array.isArray(c.relationship_triples) && c.relationship_triples.length
                    ? c.relationship_triples.map((t) => ({ predicate: t.predicate || '', object: t.object || '' }))
                    : triplesFromRels,
            import_source: c.import_source || c.imported_from || c.meta_import_source || '',
            import_review_recommended: c.import_review_recommended === true,
            _base: c,
        };
        setChar(next);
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
            const pick = (k, from) => {
                const v = from[k];
                if (v == null || String(v).trim() === '') return;
                if (prev[k] != null && String(prev[k]).trim() !== '') return;
                next[k] = v;
            };
            pick('name', data);
            pick('personality', data);
            if (data.speaking_style && !(prev.speech_style || '').trim()) next.speech_style = data.speaking_style;
            pick('background', data);
            pick('first_message', data);
            if (data.example_dialogue && !(prev.mes_example || '').trim()) next.mes_example = data.example_dialogue;
            const wf = data.world_fields;
            if (wf && typeof wf === 'object') {
                const merged = { ...prev.world_fields };
                for (const [k, v] of Object.entries(wf)) {
                    if (merged[k] == null || String(merged[k]).trim() === '') merged[k] = v;
                }
                next.world_fields = merged;
            }
            next._base = keepBase;
            return next;
        });
        const rel = data.suggested_relationships;
        if (Array.isArray(rel) && rel.length) {
            setRelSuggestions(rel.map((r) => ({ predicate: r.predicate || '', object: r.object || '' })));
        }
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
            setAnalystBanner('Analyst complete — review and save.');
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
            first_message: char.first_message || undefined,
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
        if (!body.goals) body.goals = ['Survive the scene'];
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

    const save = async () => {
        if (!char.name.trim()) return;
        setSaveState('saving');
        try {
            const { key, body } = buildPayload();
            const res = await fetch(`${base}/api/studio/character/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_id: effectiveWorld,
                    char_key: isNew ? key : charId,
                    character: body,
                    persist_semantic: true,
                    is_override: effectiveWorld !== 'standalone',
                }),
            });
            if (!res.ok) {
                const t = await res.text();
                setSaveState(`err:${t}`);
                return;
            }
            setSaveState('ok');
            setBaselineSnap(currentSnap);
            onDirtyChange?.(false);
            onSaved?.({ worldId: effectiveWorld, charKey: key, isNew });
            setTimeout(() => setSaveState(''), 2000);
        } catch (e) {
            setSaveState(`err:${e}`);
        }
    };

    const charKeyForPortrait = isNew ? slugify(char.name) || 'draft' : charId;

    return (
        <div className="et-studio-editor et-studio-editor--char">
            <div className="et-studio-editor__col et-studio-editor__col--seed">
                {effectiveWorld !== 'standalone' && (
                    <div style={{ background: 'var(--accent)', color: 'var(--accent-text)', padding: '12px', borderRadius: 'var(--radius)', marginBottom: '16px', fontSize: '12px', fontWeight: '500' }}>
                        You are editing this character for <strong>{effectiveWorld}</strong>. These changes will only take place in the {effectiveWorld} world.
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
                            title={`RULES — ${char.name}`}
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
                    <PrimaryButton
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        disabled={!char.name.trim() || saveState === 'saving'}
                        onClick={save}
                    >
                        {saveState === 'saving' ? 'Saving…' : saveState === 'ok' ? 'Saved' : 'Save'}
                    </PrimaryButton>
                </div>
                {isPersona ? <div className="et-studio-persona-tag">PERSONA</div> : null}
                {(char.import_review_recommended && (char.import_source || '').trim()) ? (
                    <div className="et-studio-import-hint-banner" role="status">
                        imported from <span className="et-studio-import-hint-strong">{char.import_source}</span> —
                        Review and edit before use
                        <GhostButton
                            type="button"
                            className="et-studio-import-hint-dismiss"
                            onClick={() => setChar((c) => ({ ...c, import_review_recommended: false }))}
                            title="Dismiss (banner returns after reload until you save)"
                        >
                            dismiss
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
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Example dialogue</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={4}
                        value={char.mes_example}
                        onChange={(e) => setChar((c) => ({ ...c, mes_example: e.target.value }))}
                    />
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
                    </>
                ) : null}
            </div>
        </div>
    );
}
