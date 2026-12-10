import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import GhostButton from '../ui/GhostButton';
import CustomSelect from '../ui/CustomSelect';
import PrimaryButton from '../ui/PrimaryButton';
import WingSection, { WingAccordion } from './WingSection';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { API_BASE } from '../../utils/apiBase';
import { GOD_VALENCE_OPTIONS } from '../../constants/godMoods';

const WEATHER_CHIPS = ['Clear', 'Overcast', 'Rain', 'Storm', 'Fog', 'Snow'];

function fieldLabel(name) {
    return String(name || '').trim();
}

function CharacterPlaceChip({ row, busy, onSet }) {
    const [editing, setEditing] = useState(false);
    const [label, setLabel] = useState(row.location || '');
    useEffect(() => {
        setLabel(row.location || '');
        setEditing(false);
    }, [row.name, row.location]);

    const commit = () => {
        const next = label.trim();
        setEditing(false);
        if (!next || next === String(row.location || '').trim()) return;
        onSet(row.name, next);
    };

    return (
        <li className="et-god-cast-chip">
            <span className="et-god-cast-chip__name">{row.name}</span>
            {editing ? (
                <input
                    className="et-god-inline-input"
                    value={label}
                    onChange={(e) => setLabel(e.target.value)}
                    onBlur={commit}
                    onKeyDown={(e) => {
                        if (e.key === 'Enter') commit();
                        if (e.key === 'Escape') {
                            setLabel(row.location || '');
                            setEditing(false);
                        }
                    }}
                    autoFocus
                    disabled={busy}
                    aria-label={`${row.name} place`}
                />
            ) : (
                <button
                    type="button"
                    className="et-god-cast-chip__place"
                    disabled={busy}
                    title="Click to change place"
                    onClick={() => setEditing(true)}
                >
                    {row.location?.trim() || 'Somewhere…'}
                </button>
            )}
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
    liveWeather = '',
    liveCombat = false,
}) {
    const [snap, setSnap] = useState(null);
    const [loadError, setLoadError] = useState('');
    const loadGenRef = useRef(0);
    const [spawnName, setSpawnName] = useState('');
    const [stageName, setStageName] = useState('');
    const [stageHp, setStageHp] = useState('40');
    const [relSubject, setRelSubject] = useState('');
    const [relObject, setRelObject] = useState('');
    const [relPredicate, setRelPredicate] = useState('trusts');
    const [relStrength, setRelStrength] = useState('0.6');
    const [relValence, setRelValence] = useState('neutral');
    const [threadEntity, setThreadEntity] = useState('');
    const [threadGoal, setThreadGoal] = useState('');
    const [itinLabel, setItinLabel] = useState('');
    const [commitWhat, setCommitWhat] = useState('');
    const [cardSlug, setCardSlug] = useState('');
    const [cardLabel, setCardLabel] = useState('');
    const [busy, setBusy] = useState(false);

    const loadState = useCallback(async () => {
        const gen = ++loadGenRef.current;
        try {
            const res = await fetch(`${API_BASE}/api/god/state`);
            const data = await res.json().catch(() => ({}));
            if (gen !== loadGenRef.current) return;
            if (!res.ok) {
                const msg = errorFromResponseBody(data, res.status) || 'Could not load sandbox';
                setLoadError(msg);
                setSnap(null);
                onNotify?.(msg, 'error');
                return;
            }
            setLoadError('');
            setSnap(data.god || data);
        } catch (err) {
            if (gen !== loadGenRef.current) return;
            const msg = describeApiError(err, 'Could not load sandbox');
            setLoadError(msg);
            setSnap(null);
            onNotify?.(msg, 'error');
        }
    }, [onNotify]);

    useEffect(() => {
        if (!editsOn) return undefined;
        loadState();
        return undefined;
    }, [editsOn, loadState, characters, liveWeather, liveCombat]);

    const run = useCallback(async (ops) => {
        if (!godEdit || !editsOn) return;
        setBusy(true);
        try {
            const data = await godEdit(ops);
            if (data?.god) setSnap(data.god);
            if (data?.errors?.length) onNotify?.(data.errors[0], 'error');
        } finally {
            setBusy(false);
        }
    }, [godEdit, editsOn, onNotify]);

    const weatherNow = String(snap?.weather ?? '').trim();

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
        <div className={`et-god-panel${editsOn ? ' et-god-panel--live' : ''}`}>
            <div className="et-god-panel__head">
                <label className="wing-set-toggle et-god-unlock">
                    <input
                        type="checkbox"
                        checked={!!editsOn}
                        onChange={(e) => onEditsChange?.(e.target.checked)}
                    />
                    <span>Unlock edits</span>
                </label>
                {editsOn ? (
                    <span className="et-god-panel__pause" role="status">Paused</span>
                ) : null}
            </div>

            {!editsOn ? (
                <ul className="et-god-guide">
                    <li><strong>Chrono strip</strong> — click location, day, time, weather</li>
                    <li><strong>Vitals</strong> — click HP / energy on character cards</li>
                    <li><strong>God drawer</strong> — combat, cast places, stage, threads</li>
                </ul>
            ) : (
                <>
                    <p className="et-god-hint">
                        Scene time and place edit on the chrono strip. Sheet vitals edit on the cards.
                    </p>
                    {loadError ? (
                        <>
                            <p className="et-god-empty" role="alert">{loadError}</p>
                            <GhostButton type="button" className="et-btn--sm" onClick={loadState}>
                                Retry
                            </GhostButton>
                        </>
                    ) : snap ? (
                    <>
                    <section className="et-god-quick" aria-label="Quick scene">
                        <div className="et-god-quick__row">
                            <button
                                type="button"
                                className={`et-god-toggle${snap?.combat_active ? ' is-on' : ''}`}
                                disabled={busy}
                                aria-pressed={!!snap?.combat_active}
                                onClick={() => run([{ op: 'combat', active: !snap?.combat_active }])}
                            >
                                <span className="et-god-toggle__lbl">Combat</span>
                                <span className="et-god-toggle__val">{snap?.combat_active ? 'On' : 'Off'}</span>
                            </button>
                            <div className="et-god-scene-pill" title="Current scene">
                                <span className="et-god-scene-pill__lbl">Scene</span>
                                <span className="et-god-scene-pill__val">{scene?.trim() || '—'}</span>
                            </div>
                        </div>
                        <div className="et-god-chip-row" role="group" aria-label="Weather">
                            {WEATHER_CHIPS.map((w) => (
                                <button
                                    key={w}
                                    type="button"
                                    className={`et-god-chip${weatherNow.toLowerCase() === w.toLowerCase() ? ' is-active' : ''}`}
                                    disabled={busy}
                                    onClick={() => run([{ op: 'weather', weather: w }])}
                                >
                                    {w}
                                </button>
                            ))}
                        </div>
                    </section>

                    <section className="et-god-cast" aria-label="Cast places">
                        <h3 className="et-god-cast__title">Cast places</h3>
                        <ul className="et-god-cast-list">
                            {(snap?.characters || []).map((row) => (
                                <CharacterPlaceChip
                                    key={row.name}
                                    row={row}
                                    busy={busy}
                                    onSet={(name, label) => run([{ op: 'location', entity: name, label }])}
                                />
                            ))}
                        </ul>
                        {!snap?.characters?.length ? (
                            <p className="et-god-empty">No cast in scene yet.</p>
                        ) : null}
                    </section>

                    <WingAccordion defaultOpenId="stage">
                        <WingSection id="stage" title="Stage" defaultOpen>
                            <div className="et-god-stack">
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
                                </div>
                            </div>
                        </WingSection>

                        <WingSection id="relations" title="Relations">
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
                                <div className="et-god-row">
                                    <input
                                        className="et-studio-input"
                                        value={relStrength}
                                        onChange={(e) => setRelStrength(e.target.value)}
                                        placeholder="0.6"
                                        aria-label="Strength"
                                    />
                                    <CustomSelect value={relValence} options={GOD_VALENCE_OPTIONS} onChange={setRelValence} aria-label="Valence" />
                                </div>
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
                        </WingSection>

                        <WingSection id="threads" title="Threads">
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
                            <div className="et-god-stack">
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
                            </div>
                        </WingSection>

                        <WingSection id="itinerary" title="Itinerary">
                            <ul className="et-god-list">
                                {(snap?.itinerary || []).map((stop) => (
                                    <li key={stop.id || stop.label} className="et-god-list__row">
                                        <span>{stop.label} · {stop.status || 'pending'}</span>
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            disabled={busy}
                                            onClick={() => run([{ op: 'itinerary', action: 'complete_stop', stop_id: stop.id }])}
                                        >
                                            Done
                                        </GhostButton>
                                    </li>
                                ))}
                            </ul>
                            <div className="et-god-row">
                                <input
                                    className="et-studio-input"
                                    value={itinLabel}
                                    onChange={(e) => setItinLabel(e.target.value)}
                                    placeholder="Stop label"
                                    aria-label="Itinerary stop"
                                />
                                <GhostButton
                                    type="button"
                                    className="et-btn--sm"
                                    disabled={busy || !itinLabel.trim()}
                                    onClick={() => {
                                        run([{ op: 'itinerary', action: 'set_stops', label: itinLabel.trim() }]);
                                        setItinLabel('');
                                    }}
                                >
                                    Set
                                </GhostButton>
                                <GhostButton
                                    type="button"
                                    className="et-btn--sm"
                                    disabled={busy}
                                    onClick={() => run([{ op: 'itinerary', action: 'clear' }])}
                                >
                                    Clear
                                </GhostButton>
                            </div>
                        </WingSection>

                        <WingSection id="commitments" title="Commitments">
                            <ul className="et-god-list">
                                {(snap?.commitments || []).map((row) => (
                                    <li key={row.id || row.what} className="et-god-list__row">
                                        <span>{row.who}: {row.what} · {row.status}</span>
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            disabled={busy}
                                            onClick={() => run([{ op: 'commitment', action: 'keep', id: row.id }])}
                                        >
                                            Keep
                                        </GhostButton>
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            disabled={busy}
                                            onClick={() => run([{ op: 'commitment', action: 'break', id: row.id }])}
                                        >
                                            Break
                                        </GhostButton>
                                    </li>
                                ))}
                            </ul>
                            <div className="et-god-row">
                                <input
                                    className="et-studio-input"
                                    value={commitWhat}
                                    onChange={(e) => setCommitWhat(e.target.value)}
                                    placeholder="Promise"
                                    aria-label="Commitment"
                                />
                                <GhostButton
                                    type="button"
                                    className="et-btn--sm"
                                    disabled={busy || !commitWhat.trim()}
                                    onClick={() => {
                                        run([{ op: 'commitment', action: 'set', what: commitWhat.trim() }]);
                                        setCommitWhat('');
                                    }}
                                >
                                    Add
                                </GhostButton>
                            </div>
                        </WingSection>

                        <WingSection id="story-card" title="Story card">
                            <div className="et-god-stack">
                                <input
                                    className="et-studio-input"
                                    value={cardSlug}
                                    onChange={(e) => setCardSlug(e.target.value)}
                                    placeholder="Slug / id"
                                    aria-label="Story card slug"
                                />
                                <input
                                    className="et-studio-input"
                                    value={cardLabel}
                                    onChange={(e) => setCardLabel(e.target.value)}
                                    placeholder="Label"
                                    aria-label="Story card label"
                                />
                                <GhostButton
                                    type="button"
                                    className="et-btn--sm"
                                    disabled={busy || !cardSlug.trim()}
                                    onClick={() => {
                                        run([{
                                            op: 'story_card',
                                            slug: cardSlug.trim(),
                                            label: cardLabel.trim() || cardSlug.trim(),
                                        }]);
                                        setCardSlug('');
                                        setCardLabel('');
                                    }}
                                >
                                    Upsert card
                                </GhostButton>
                            </div>
                        </WingSection>
                    </WingAccordion>
                    </>
                    ) : null}
                </>
            )}
        </div>
    );
}
