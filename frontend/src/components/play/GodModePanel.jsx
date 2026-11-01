import { useCallback, useEffect, useMemo, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import CustomSelect from '../ui/CustomSelect';
import PrimaryButton from '../ui/PrimaryButton';
import { API_BASE } from '../../utils/apiBase';
import { GOD_VALENCE_OPTIONS } from '../../constants/godMoods';

function fieldLabel(name) {
    return String(name || '').trim();
}

function CharacterPlaceRow({ row, busy, onSet }) {
    const [label, setLabel] = useState(row.location || '');
    useEffect(() => {
        setLabel(row.location || '');
    }, [row.name, row.location]);
    return (
        <li className="et-god-list__row et-god-list__row--stack">
            <span>{row.name}</span>
            <div className="et-god-row">
                <input
                    className="et-studio-input"
                    value={label}
                    onChange={(e) => setLabel(e.target.value)}
                    placeholder="Where they are"
                    aria-label={`${row.name} place`}
                />
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    disabled={busy || !label.trim()}
                    onClick={() => onSet(row.name, label.trim())}
                >
                    Set
                </GhostButton>
            </div>
        </li>
    );
}

export default function GodModePanel({
    characters = [],
    scene = '',
    godEdit,
    onNotify,
    editsOn = false,
    onEditsChange,
}) {
    const [snap, setSnap] = useState(null);
    const [location, setLocation] = useState(scene || '');
    const [spawnName, setSpawnName] = useState('');
    const [stageName, setStageName] = useState('');
    const [stageHp, setStageHp] = useState('40');
    const [relSubject, setRelSubject] = useState('');
    const [relObject, setRelObject] = useState('');
    const [relPredicate, setRelPredicate] = useState('trusts');
    const [relStrength, setRelStrength] = useState('0.6');
    const [relValence, setRelValence] = useState('neutral');
    const [weather, setWeather] = useState('');
    const [threadEntity, setThreadEntity] = useState('');
    const [threadGoal, setThreadGoal] = useState('');
    const [busy, setBusy] = useState(false);

    const loadState = useCallback(async () => {
        try {
            const res = await fetch(`${API_BASE}/api/god/state`);
            if (!res.ok) return;
            const data = await res.json();
            setSnap(data.god || data);
            if (data.scene) setLocation(data.scene);
            const w = data.god?.weather ?? data.weather;
            if (w != null) setWeather(String(w));
        } catch {
            /* ignore */
        }
    }, []);

    useEffect(() => {
        if (!editsOn) return undefined;
        loadState();
        return undefined;
    }, [editsOn, loadState, characters]);

    const run = useCallback(async (ops) => {
        if (!godEdit || !editsOn) return;
        setBusy(true);
        try {
            const data = await godEdit(ops);
            if (data?.god) {
                setSnap(data.god);
                if (data.god.weather != null) setWeather(String(data.god.weather));
            }
            if (data?.errors?.length) onNotify?.(data.errors[0], 'error');
        } finally {
            setBusy(false);
        }
    }, [godEdit, editsOn, onNotify]);

    const catalogOptions = useMemo(() => {
        const names = snap?.catalog || [];
        return [{ label: 'Spawn…', value: '' }, ...names.map((n) => ({ label: n, value: n }))];
    }, [snap]);

    const rosterNames = (snap?.characters || []).map((c) => c.name).filter(Boolean);
    const nameOptions = useMemo(
        () => [{ label: 'Who', value: '' }, ...rosterNames.map((n) => ({ label: n, value: n }))],
        [rosterNames],
    );

    return (
        <div className="et-god-panel">
            <label className="wing-set-toggle">
                <input
                    type="checkbox"
                    checked={!!editsOn}
                    onChange={(e) => onEditsChange?.(e.target.checked)}
                />
                <span>Unlock edits</span>
            </label>

            {editsOn ? (
                <p className="et-god-panel__pause" role="status">Paused</p>
            ) : (
                <ul className="et-god-guide">
                    <li><strong>Scene</strong> — scene name, weather, combat</li>
                    <li><strong>Cast</strong> — place, relations, who is here</li>
                    <li><strong>Threads</strong> — what someone is after</li>
                </ul>
            )}

            {editsOn ? (
                <>
            <section className="wing-section">
                <h3 className="wing-section-title">Scene</h3>
                <div className="et-god-row">
                    <input
                        className="et-studio-input"
                        value={location}
                        onChange={(e) => setLocation(e.target.value)}
                        placeholder="Location"
                        aria-label="Location"
                    />
                    <GhostButton type="button" className="et-btn--sm" disabled={busy} onClick={() => run([{ op: 'location', label: location }])}>
                        Set
                    </GhostButton>
                </div>
                <div className="et-god-row">
                    <GhostButton
                        type="button"
                        className="et-btn--sm"
                        disabled={busy}
                        aria-pressed={!!snap?.combat_active}
                        onClick={() => run([{ op: 'combat', active: !snap?.combat_active }])}
                    >
                        Combat: {snap?.combat_active ? 'On' : 'Off'}
                    </GhostButton>
                </div>
                <div className="et-god-row">
                    <input
                        className="et-studio-input"
                        value={weather}
                        onChange={(e) => setWeather(e.target.value)}
                        placeholder="Weather"
                        aria-label="Weather"
                    />
                    <GhostButton type="button" className="et-btn--sm" disabled={busy} onClick={() => run([{ op: 'weather', weather }])}>
                        Set
                    </GhostButton>
                </div>
            </section>

            <section className="wing-section">
                <h3 className="wing-section-title">Place</h3>
                <ul className="et-god-list">
                    {(snap?.characters || []).map((row) => (
                        <CharacterPlaceRow
                            key={row.name}
                            row={row}
                            busy={busy}
                            onSet={(name, label) => run([{ op: 'location', entity: name, label }])}
                        />
                    ))}
                </ul>
            </section>

            <section className="wing-section">
                <h3 className="wing-section-title">Relations</h3>
                <div className="et-god-stack">
                    <CustomSelect value={relSubject} options={nameOptions} onChange={setRelSubject} aria-label="Subject" />
                    <input
                        className="et-studio-input"
                        value={relPredicate}
                        onChange={(e) => setRelPredicate(e.target.value)}
                        placeholder="trusts"
                        aria-label="Predicate"
                    />
                    <CustomSelect value={relObject} options={nameOptions} onChange={setRelObject} aria-label="Object" />
                    <input
                        className="et-studio-input"
                        value={relStrength}
                        onChange={(e) => setRelStrength(e.target.value)}
                        placeholder="0.6"
                        aria-label="Strength"
                    />
                    <CustomSelect value={relValence} options={GOD_VALENCE_OPTIONS} onChange={setRelValence} aria-label="Valence" />
                    <GhostButton
                        type="button"
                        className="et-btn--sm"
                        disabled={busy || !relSubject || !relObject}
                        onClick={() => run([{
                            op: 'relation',
                            subject: relSubject,
                            object: relObject,
                            predicate: relPredicate || 'related',
                            strength: Number(relStrength) || 0.5,
                            valence: relValence,
                        }])}
                    >
                        Set edge
                    </GhostButton>
                </div>
                <ul className="et-god-list">
                    {(snap?.relations || []).slice(0, 24).map((rel, idx) => (
                        <li key={`${rel.subject}-${rel.predicate}-${rel.object}-${idx}`} className="et-god-list__row">
                            <span>
                                {rel.subject} {rel.predicate} {rel.object}
                                {rel.source_turn != null && rel.source_turn !== '' ? ` · turn ${rel.source_turn}` : ''}
                            </span>
                        </li>
                    ))}
                </ul>
            </section>

            <section className="wing-section">
                <h3 className="wing-section-title">Stage</h3>
                <CustomSelect value={spawnName} options={catalogOptions} onChange={setSpawnName} aria-label="Catalog spawn" />
                <GhostButton type="button" className="et-btn--sm" disabled={busy || !spawnName} onClick={() => run([{ op: 'spawn', name: spawnName }])}>
                    Spawn
                </GhostButton>
                <input
                    className="et-studio-input"
                    value={stageName}
                    onChange={(e) => setStageName(e.target.value)}
                    placeholder="Session NPC"
                    aria-label="Session NPC name"
                />
                <div className="et-god-row">
                    <input
                        className="et-studio-input"
                        value={stageHp}
                        onChange={(e) => setStageHp(e.target.value)}
                        placeholder="HP"
                        aria-label="HP"
                    />
                </div>
                <PrimaryButton
                    type="button"
                    disabled={busy || !fieldLabel(stageName)}
                    onClick={() => run([{
                        op: 'stage',
                        name: stageName.trim(),
                        hp: Number(stageHp) || 40,
                        combat: true,
                    }])}
                >
                    Stage boss
                </PrimaryButton>
            </section>

            <section className="wing-section">
                <h3 className="wing-section-title">Threads</h3>
                <ul className="et-god-list">
                    {(snap?.agendas || []).map((ag) => (
                        <li key={ag.id || ag.goal} className="et-god-list__row">
                            <span>{ag.entity_name}: {ag.goal}</span>
                            <GhostButton
                                type="button"
                                className="et-btn--sm"
                                disabled={busy}
                                onClick={() => run([{ op: 'agenda', action: 'resolve', id: ag.id }])}
                            >
                                Resolve
                            </GhostButton>
                        </li>
                    ))}
                </ul>
                <CustomSelect value={threadEntity} options={nameOptions} onChange={setThreadEntity} aria-label="Thread owner" />
                <input
                    className="et-studio-input"
                    value={threadGoal}
                    onChange={(e) => setThreadGoal(e.target.value)}
                    placeholder="Goal"
                    aria-label="Thread goal"
                />
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    disabled={busy || !threadEntity || !threadGoal.trim()}
                    onClick={() => run([{ op: 'agenda', action: 'create', entity: threadEntity, goal: threadGoal.trim() }])}
                >
                    Add thread
                </GhostButton>
            </section>
                </>
            ) : null}
        </div>
    );
}
