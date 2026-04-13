import { useCallback, useEffect, useRef, useState } from 'react';
import NarrativeSeed from './components/NarrativeSeed';
import SchemaEditor from './components/SchemaEditor';
import TechniqueList from './components/TechniqueList';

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

export default function WorldEditor({
    apiBase,
    worldId,
    allCharacters,
    onSelectCharacter,
    onDirtyChange,
    onSchemaSaved,
    focusTechniquesToken = 0,
}) {
    const base = apiBase.replace(/\/$/, '');
    const [seed, setSeed] = useState('');
    const [displayName, setDisplayName] = useState('');
    const [mechanics, setMechanics] = useState(false);
    const [lore, setLore] = useState(false);
    const [schemaRows, setSchemaRows] = useState([]);
    const [techniques, setTechniques] = useState({});
    const [analystBusy, setAnalystBusy] = useState(false);
    const [analystErr, setAnalystErr] = useState('');
    const [pendingLoreChunks, setPendingLoreChunks] = useState(null);
    const [schemaSuggest, setSchemaSuggest] = useState([]);
    const [techSuggest, setTechSuggest] = useState([]);
    const [schemaBanner, setSchemaBanner] = useState('');
    const techniquesRef = useRef(null);

    useEffect(() => {
        if (!focusTechniquesToken) return;
        techniquesRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, [focusTechniquesToken, worldId, mechanics]);

    const load = useCallback(async () => {
        if (!worldId) return;
        const r = await fetch(`${base}/api/studio/world/${encodeURIComponent(worldId)}`);
        if (!r.ok) return;
        const d = await r.json();
        setDisplayName(d.config?.world_name || worldId);
        setMechanics(d.config?.mechanics === true);
        setLore(d.config?.lore === true);
        setSchemaRows(Array.isArray(d.config?.character_schema) ? d.config.character_schema : []);
        const tech = d.techniques && typeof d.techniques === 'object' ? d.techniques : {};
        const normalized = {};
        for (const [k, v] of Object.entries(tech)) {
            if (typeof v === 'string') normalized[k] = { description: v, cost: '', requirements: '' };
            else if (v && typeof v === 'object') normalized[k] = v;
        }
        setTechniques(normalized);
        setSeed(worldSeedFromRules(d.world_rules));
    }, [base, worldId]);

    useEffect(() => {
        load();
    }, [load]);

    const pushConfig = async (m, l) => {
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

    const runAnalyst = async () => {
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
            if (Array.isArray(d.suggested_techniques)) setTechSuggest(d.suggested_techniques);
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
            }),
        });
        setPendingLoreChunks(null);
        load();
        onDirtyChange?.(true);
    };

    const inWorldChars = (allCharacters || []).filter((c) => c.world_id === worldId);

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
                />
                {pendingLoreChunks?.length ? (
                    <div className="et-studio-pending">
                        <p className="et-studio-muted">{pendingLoreChunks.length} lore chunk(s) ready.</p>
                        <button type="button" className="et-studio-btn et-studio-btn--primary" onClick={applyLoreChunks}>
                            Write lore chunks to world.json
                        </button>
                    </div>
                ) : null}
            </div>
            <div className="et-studio-editor__col et-studio-editor__col--fields">
                <div className="et-studio-editor__head">
                    <h2 className="et-studio-h2">World</h2>
                    <button
                        type="button"
                        className="et-studio-btn et-studio-btn--primary"
                        onClick={async () => {
                            await fetch(`${base}/api/studio/world/save`, {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({
                                    world_id: worldId,
                                    lore_chunks: [],
                                    name: displayName || undefined,
                                }),
                            });
                            onDirtyChange?.(false);
                        }}
                    >
                        Save world meta
                    </button>
                </div>
                {analystErr ? <div className="et-studio-banner et-studio-banner--err">{analystErr}</div> : null}
                {analystBusy ? (
                    <p className="et-studio-analyst-hint">
                        <span className="et-studio-dot" /> Analyst running…
                    </p>
                ) : null}

                <label className="et-studio-field">
                    <span className="et-studio-field__l">Display name</span>
                    <input
                        type="text"
                        className="et-studio-input"
                        value={displayName}
                        onChange={(e) => {
                            setDisplayName(e.target.value);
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

                {mechanics ? (
                    <>
                        {schemaBanner ? <div className="et-studio-banner et-studio-banner--warn">{schemaBanner}</div> : null}
                        {schemaSuggest.length ? (
                            <div className="et-studio-chips">
                                {schemaSuggest.map((s, i) => (
                                    <div key={`${s.name}-${i}`} className="et-studio-chip">
                                        <span>
                                            Add &apos;{s.name}&apos; ({s.type || 'text'})?
                                        </span>
                                        <button
                                            type="button"
                                            className="et-studio-chip__btn"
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
                                        >
                                            Add
                                        </button>
                                        <button
                                            type="button"
                                            className="et-studio-chip__x"
                                            onClick={() => setSchemaSuggest((x) => x.filter((_, j) => j !== i))}
                                        >
                                            ×
                                        </button>
                                    </div>
                                ))}
                            </div>
                        ) : null}
                        <SchemaEditor rows={schemaRows} onChange={(r) => { setSchemaRows(r); onDirtyChange?.(true); }} />
                        <button type="button" className="et-studio-btn" onClick={saveSchema}>
                            Save schema
                        </button>

                        <div ref={techniquesRef}>
                            <TechniqueList
                                techniques={techniques}
                                onChange={(t) => {
                                    setTechniques(t);
                                    onDirtyChange?.(true);
                                }}
                                suggestionChips={techSuggest}
                                onAddSuggestion={(s) => {
                                    setTechniques((prev) => ({
                                        ...prev,
                                        [s.name]: { description: s.description || '', cost: '', requirements: '' },
                                    }));
                                    setTechSuggest((x) => x.filter((y) => y.name !== s.name));
                                }}
                                onDismissSuggestion={(i) => setTechSuggest((x) => x.filter((_, j) => j !== i))}
                            />
                            <button type="button" className="et-studio-btn" onClick={saveTechniques}>
                                Save techniques
                            </button>
                        </div>
                    </>
                ) : null}

                <section className="et-studio-section">
                    <h3 className="et-studio-h3">Characters in this world</h3>
                    <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                        <ul className="et-studio-wc-list">
                            {inWorldChars.length === 0 ? <li className="et-studio-muted">None</li> : null}
                            {inWorldChars.map((c) => (
                                <li key={`${c.world_id}:${c.char_id}`} className="et-studio-wc-row">
                                    <span>{c.name}</span>
                                    <button
                                        type="button"
                                        className="et-studio-linkish"
                                        onClick={() => onSelectCharacter(c.world_id, c.char_id)}
                                    >
                                        Edit
                                    </button>
                                </li>
                            ))}
                        </ul>
                    </div>
                </section>
            </div>
        </div>
    );
}
