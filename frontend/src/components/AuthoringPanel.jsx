import { useState, useEffect, useCallback } from 'react';

const emptyChar = {
    name: '',
    slug: '',
    portrait: '',
    age: '',
    gender: '',
    height: '',
    species: '',
    eye_color: '',
    fav_food: '',
    appearance: '',
    personality: '',
    psychology_and_rp: '',
    speech_style: '',
    combat_behavior: '',
    activity_style: '',
    goals: '',
    enemies: '',
    relationships: '',
    conditions: '',
    base_techniques: '',
    unlocked_techniques: '',
    form: 'base',
    dialogue_templates: '',
};

/**
 * Form → server writes engine JSON (no LLM). Placeholders: {user} {character} {world}
 * variant: "compact" = collapsible (setup embed); "page" = full screen builder
 */
export default function AuthoringPanel({ apiBase, worldName, setWorldName, onRosterRefresh, variant = 'compact' }) {
    const [worlds, setWorlds] = useState([]);
    const [tab, setTab] = useState('world');
    const [msg, setMsg] = useState(null);
    const [err, setErr] = useState(null);

    const [wSlug, setWSlug] = useState('');
    const [wDisplay, setWDisplay] = useState('');
    const [wDirective, setWDirective] = useState('');
    const [wNarrator, setWNarrator] = useState('');
    const [wSetting, setWSetting] = useState('');
    const [wMagic, setWMagic] = useState('special ability');
    const [wUlt, setWUlt] = useState('ultimate move');
    const [wRes, setWRes] = useState('Stamina');
    const [wSecondRes, setWSecondRes] = useState(true);
    const [wOverwrite, setWOverwrite] = useState(false);

    const [charWorld, setCharWorld] = useState(worldName || 'jjk');
    const [char, setChar] = useState(emptyChar);

    const [techWorld, setTechWorld] = useState(worldName || 'jjk');
    const [techText, setTechText] = useState('');
    const [techReplace, setTechReplace] = useState(false);

    const loadWorlds = useCallback(() => {
        fetch(`${apiBase}/api/worlds`)
            .then((r) => r.json())
            .then((d) => setWorlds(d.worlds || []))
            .catch(() => setWorlds([]));
    }, [apiBase]);

    useEffect(() => {
        loadWorlds();
    }, [loadWorlds]);

    useEffect(() => {
        if (worldName) {
            setCharWorld(worldName);
            setTechWorld(worldName);
        }
    }, [worldName]);

    const flash = (m, isError = false) => {
        setErr(isError ? m : null);
        setMsg(!isError ? m : null);
        setTimeout(() => {
            setMsg(null);
            setErr(null);
        }, 8000);
    };

    const submitWorld = async (e) => {
        e.preventDefault();
        setErr(null);
        try {
            const res = await fetch(`${apiBase}/api/authoring/create-world`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world_slug: wSlug.trim().toLowerCase(),
                    display_name: wDisplay.trim(),
                    system_directive: wDirective,
                    narrator_style: wNarrator,
                    setting_blob: wSetting,
                    world_json_key: 'setting',
                    magic_system_label: wMagic,
                    ultimate_label: wUlt,
                    resource_label: wRes,
                    include_second_resource: wSecondRes,
                    overwrite: wOverwrite,
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const d = data.detail;
                const msg = Array.isArray(d) ? d.map((x) => x.msg || x).join('; ') : (d || res.statusText);
                throw new Error(msg);
            }
            flash(`World “${data.world}” ready.`);
            setWorldName(data.world);
            loadWorlds();
            if (onRosterRefresh) onRosterRefresh(data.world);
        } catch (x) {
            flash(x.message || String(x), true);
        }
    };

    const submitChar = async (e) => {
        e.preventDefault();
        setErr(null);
        try {
            const res = await fetch(`${apiBase}/api/authoring/character`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ world: charWorld.trim().toLowerCase(), ...char }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const d = data.detail;
                const msg = Array.isArray(d) ? d.map((x) => x.msg || x).join('; ') : (d || res.statusText);
                throw new Error(msg);
            }
            flash(`Saved character “${data.name}” (${data.key}).`);
            if (onRosterRefresh) onRosterRefresh(charWorld);
        } catch (x) {
            flash(x.message || String(x), true);
        }
    };

    const submitTech = async (e) => {
        e.preventDefault();
        setErr(null);
        try {
            const res = await fetch(`${apiBase}/api/authoring/techniques`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    world: techWorld.trim().toLowerCase(),
                    text: techText,
                    replace: techReplace,
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const d = data.detail;
                const msg = Array.isArray(d) ? d.map((x) => x.msg || x).join('; ') : (d || res.statusText);
                throw new Error(msg);
            }
            flash(`Saved ${data.count} technique(s).`);
            setTechText('');
        } catch (x) {
            flash(x.message || String(x), true);
        }
    };

    const setField = (k, v) => setChar((prev) => ({ ...prev, [k]: v }));

    const core = (
        <>
            {msg && <div style={{ color: '#8fd3a8', fontSize: '0.7rem', marginBottom: '0.5rem' }}>{msg}</div>}
            {err && <div style={{ color: '#f88', fontSize: '0.7rem', marginBottom: '0.5rem' }}>{err}</div>}

            <div style={{ display: 'flex', gap: '0.35rem', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
                {['world', 'character', 'techniques'].map((t) => (
                    <button
                        key={t}
                        type="button"
                        className={`btn-knt ${tab === t ? '' : ''}`}
                        onClick={() => setTab(t)}
                        style={{
                            opacity: tab === t ? 1 : 0.55,
                            fontSize: '0.65rem',
                            textTransform: 'uppercase',
                            letterSpacing: '0.06em',
                        }}
                    >
                        {t}
                    </button>
                ))}
            </div>

            {tab === 'world' && (
                <form onSubmit={submitWorld} className="authoring-form">
                    <div className="sf-grid" style={{ gap: '0.5rem' }}>
                        <div className="sf">
                            <label>World id (folder name)</label>
                            <input value={wSlug} onChange={(e) => setWSlug(e.target.value)} placeholder="e.g. demon_slayer" autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Display title</label>
                            <input value={wDisplay} onChange={(e) => setWDisplay(e.target.value)} placeholder="Demon Slayer" autoComplete="off" />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>What the sim should enforce (system)</label>
                            <textarea value={wDirective} onChange={(e) => setWDirective(e.target.value)} rows={3} placeholder="Tone, safety, and what must stay consistent…" />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Narrator voice</label>
                            <textarea value={wNarrator} onChange={(e) => setWNarrator(e.target.value)} rows={2} placeholder="e.g. Cinematic, grounded, present tense…" />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Setting &amp; rules (big text dump)</label>
                            <textarea value={wSetting} onChange={(e) => setWSetting(e.target.value)} rows={8} placeholder="Lore, physics, factions — everything the model should respect." />
                        </div>
                        <div className="sf">
                            <label>Fantasy “power” label (optional)</label>
                            <input value={wMagic} onChange={(e) => setWMagic(e.target.value)} />
                        </div>
                        <div className="sf">
                            <label>“Ultimate” label (optional)</label>
                            <input value={wUlt} onChange={(e) => setWUlt(e.target.value)} />
                        </div>
                        <div className="sf">
                            <label>Second meter name</label>
                            <input value={wRes} onChange={(e) => setWRes(e.target.value)} />
                        </div>
                        <div className="sf" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', cursor: 'pointer' }}>
                                <input type="checkbox" checked={wSecondRes} onChange={(e) => setWSecondRes(e.target.checked)} />
                                Show second resource (HP + meter)
                            </label>
                        </div>
                        <div className="sf" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', cursor: 'pointer' }}>
                                <input type="checkbox" checked={wOverwrite} onChange={(e) => setWOverwrite(e.target.checked)} />
                                Overwrite if world id exists
                            </label>
                        </div>
                    </div>
                    <button type="submit" className="setup-btn" style={{ marginTop: '0.75rem', fontSize: '0.85rem' }}>
                        Create world files
                    </button>
                </form>
            )}

            {tab === 'character' && (
                <form onSubmit={submitChar} className="authoring-form">
                    <div className="sf">
                        <label>World id</label>
                        <select value={charWorld} onChange={(e) => setCharWorld(e.target.value)}>
                            {(worlds.length ? worlds : [charWorld]).map((w) => (
                                <option key={w} value={w}>
                                    {w}
                                </option>
                            ))}
                        </select>
                    </div>
                    <div className="sf-grid" style={{ marginTop: '0.5rem', gap: '0.45rem' }}>
                        <div className="sf">
                            <label>Name</label>
                            <input value={char.name} onChange={(e) => setField('name', e.target.value)} required autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Storage id (optional)</label>
                            <input value={char.slug} onChange={(e) => setField('slug', e.target.value)} placeholder="auto from name" autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Gender</label>
                            <input value={char.gender} onChange={(e) => setField('gender', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Height</label>
                            <input value={char.height} onChange={(e) => setField('height', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Species</label>
                            <input value={char.species} onChange={(e) => setField('species', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Favorite food</label>
                            <input value={char.fav_food} onChange={(e) => setField('fav_food', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Age</label>
                            <input value={char.age} onChange={(e) => setField('age', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Eye color</label>
                            <input value={char.eye_color} onChange={(e) => setField('eye_color', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf">
                            <label>Portrait URL</label>
                            <input value={char.portrait} onChange={(e) => setField('portrait', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Appearance</label>
                            <textarea value={char.appearance} onChange={(e) => setField('appearance', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Personality</label>
                            <textarea value={char.personality} onChange={(e) => setField('personality', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Psychology / RP notes</label>
                            <textarea value={char.psychology_and_rp} onChange={(e) => setField('psychology_and_rp', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Speech style</label>
                            <textarea value={char.speech_style} onChange={(e) => setField('speech_style', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Combat or activity behavior</label>
                            <textarea value={char.combat_behavior} onChange={(e) => setField('combat_behavior', e.target.value)} rows={2} placeholder="Fighting style — or how they act under pressure in non-fantasy RP" />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Goals (comma or one per line)</label>
                            <textarea value={char.goals} onChange={(e) => setField('goals', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Enemies (comma or lines)</label>
                            <textarea value={char.enemies} onChange={(e) => setField('enemies', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Relationships (one per line: Name | status)</label>
                            <textarea value={char.relationships} onChange={(e) => setField('relationships', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Conditions (comma or lines)</label>
                            <textarea value={char.conditions} onChange={(e) => setField('conditions', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Base abilities (comma or lines) — optional</label>
                            <textarea value={char.base_techniques} onChange={(e) => setField('base_techniques', e.target.value)} rows={2} />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Unlocked abilities (comma or lines) — optional</label>
                            <textarea value={char.unlocked_techniques} onChange={(e) => setField('unlocked_techniques', e.target.value)} rows={2} />
                        </div>
                        <div className="sf">
                            <label>Form tag</label>
                            <input value={char.form} onChange={(e) => setField('form', e.target.value)} autoComplete="off" />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Dialogue templates ({'{user}'} {'{character}'} {'{world}'})</label>
                            <textarea value={char.dialogue_templates} onChange={(e) => setField('dialogue_templates', e.target.value)} rows={4} placeholder={'{character}: "Example line"\n{user}: "Reply pattern"'} />
                        </div>
                    </div>
                    <button type="submit" className="setup-btn" style={{ marginTop: '0.75rem', fontSize: '0.85rem' }}>
                        Save character into world
                    </button>
                </form>
            )}

            {tab === 'techniques' && (
                <form onSubmit={submitTech}>
                    <div className="sf">
                        <label>World id</label>
                        <select value={techWorld} onChange={(e) => setTechWorld(e.target.value)}>
                            {(worlds.length ? worlds : [techWorld]).map((w) => (
                                <option key={w} value={w}>
                                    {w}
                                </option>
                            ))}
                        </select>
                    </div>
                    <div className="sf" style={{ marginTop: '0.5rem' }}>
                        <label>Techniques (Name | description per line, or blocks separated by blank lines)</label>
                        <textarea value={techText} onChange={(e) => setTechText(e.target.value)} rows={10} />
                    </div>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', marginTop: '0.5rem', cursor: 'pointer', fontSize: '0.7rem' }}>
                        <input type="checkbox" checked={techReplace} onChange={(e) => setTechReplace(e.target.checked)} />
                        Replace entire techniques file (destructive)
                    </label>
                    <button type="submit" className="setup-btn" style={{ marginTop: '0.75rem', fontSize: '0.85rem' }}>
                        Merge techniques
                    </button>
                </form>
            )}
        </>
    );

    if (variant === 'page') {
        return (
            <div className="authoring-root authoring-root--page">
                <p className="setup-authoring-lede">
                    Forms are saved as engine files on disk. Dialogue templates may use                     {'{user}'}, {'{character}'}, and {'{world}'}. Ability fields are optional for non-fantasy setups.
                </p>
                {core}
            </div>
        );
    }

    return (
        <details
            className="authoring-wrap"
            style={{ marginTop: '1.25rem', borderTop: '1px solid #333', paddingTop: '1rem' }}
        >
            <summary style={{ cursor: 'pointer', color: '#c4b8a8', fontSize: '0.78rem', letterSpacing: '0.08em' }}>
                Create world &amp; cast (forms → files)
            </summary>
            <p style={{ fontSize: '0.65rem', color: '#777', margin: '0.5rem 0 0.75rem', lineHeight: 1.45 }}>
                The server maps your fields to JSON. Use {'{user}'}, {'{character}'}, {'{world}'} in dialogue templates; they expand in prompts.
                Abilities field names stay generic — leave blank for pure slice-of-life.
            </p>
            {core}
        </details>
    );
}
