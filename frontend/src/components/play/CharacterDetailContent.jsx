import { useEffect, useState } from 'react';
import SceneSocialWeb from './SceneSocialWeb';
import TruncText from '../ui/TruncText';
import CustomSelect from '../ui/CustomSelect';
import GhostButton from '../ui/GhostButton';
import AnalystPendingMark, { analystPendingSurfaceClass } from './AnalystPendingMark';
import {
    CharacterPortrait,
    InventoryGrid,
    StatusEffectsGrid,
    SegmentedMeter,
    useCharacterSheet,
} from '../hud/characterSheetUi';
import { GOD_MOOD_OPTIONS, GOD_VALENCE_OPTIONS } from '../../constants/godMoods';
import { API_BASE } from '../../utils/apiBase';

const TEXT_FIELDS = [
    ['Appearance', 'appearance'],
    ['Personality', 'personality'],
    ['Psychology & RP', 'psychology_and_rp'],
];

const MODAL_EXTRA_FIELDS = [
    ['Backstory', 'backstory'],
    ['Goals', 'goals'],
    ['Voice', 'voice'],
];

function GodRelationForm({ subject, godEdit }) {
    const [target, setTarget] = useState('');
    const [predicate, setPredicate] = useState('trusts');
    const [strength, setStrength] = useState('0.6');
    const [valence, setValence] = useState('neutral');
    if (!godEdit) return null;
    return (
        <div className="et-god-stack">
            <input
                className="et-studio-input"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                placeholder="Toward"
                aria-label="Relation target"
            />
            <input
                className="et-studio-input"
                value={predicate}
                onChange={(e) => setPredicate(e.target.value)}
                placeholder="trusts"
                aria-label="Predicate"
            />
            <input
                className="et-studio-input"
                value={strength}
                onChange={(e) => setStrength(e.target.value)}
                placeholder="0.6"
                aria-label="Strength"
            />
            <CustomSelect value={valence} options={GOD_VALENCE_OPTIONS} onChange={setValence} aria-label="Valence" />
            <GhostButton
                type="button"
                className="et-btn--sm"
                disabled={!target.trim()}
                onClick={() => godEdit([{
                    op: 'relation',
                    subject,
                    object: target.trim(),
                    predicate: predicate.trim() || 'related',
                    strength: Number(strength) || 0.5,
                    valence,
                }])}
            >
                Set edge
            </GhostButton>
        </div>
    );
}

function DetailSection({ title, children }) {
    if (!children) return null;
    return (
        <section className="wing-char-detail__section">
            <h3 className="wing-char-detail__title">{title}</h3>
            {children}
        </section>
    );
}

function topUnresolvedGoal(agendas, name) {
    const n = String(name || '').trim().toLowerCase();
    if (!n) return '';
    const mine = (Array.isArray(agendas) ? agendas : []).filter((row) => (
        String(row.entity_name || '').trim().toLowerCase() === n
        && String(row.goal || '').trim()
        && String(row.status || 'active').toLowerCase() !== 'done'
    ));
    mine.sort((a, b) => (Number(b.priority) || 0) - (Number(a.priority) || 0));
    return String(mine[0]?.goal || '').trim();
}

export default function CharacterDetailContent({
    character,
    isPlayer = false,
    worldName = '',
    resourceConfig = [],
    showCooldowns = true,
    showStatusEffects = true,
    patchCharacter,
    godEdit,
    directStatEdit,
    systemMath = null,
    refreshKey = 0,
    variant = 'panel',
    statePending = false,
    locationPending = false,
}) {
    const { stats, cooldowns, statusList, invList } = useCharacterSheet(character, systemMath);
    const [sandboxGoal, setSandboxGoal] = useState('');
    const sandboxOn = !!directStatEdit;
    const godMode = sandboxOn && !!(patchCharacter || godEdit);
    const characterName = character?.name || '';

    useEffect(() => {
        if (!sandboxOn || !characterName) {
            setSandboxGoal('');
            return undefined;
        }
        let cancelled = false;
        (async () => {
            try {
                const res = await fetch(`${API_BASE}/api/god/state`);
                if (!res.ok) return;
                const data = await res.json();
                const agendas = data.god?.agendas || data.agendas || [];
                if (!cancelled) setSandboxGoal(topUnresolvedGoal(agendas, characterName));
            } catch {
                /* ignore */
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [sandboxOn, characterName, refreshKey]);

    if (!character) return null;
    const cdEntries = Object.entries(cooldowns || {});

    const handleStat = (key, value) => {
        if (!patchCharacter) return;
        const payload = { name: character.name };
        if (key === 'hp') payload.hp = value;
        if (key === 'energy') payload.energy = value;
        patchCharacter(payload);
    };

    const textFields = variant === 'modal'
        ? [...TEXT_FIELDS, ...MODAL_EXTRA_FIELDS]
        : TEXT_FIELDS;

    const techniques = [
        ...(character?.base_techniques || []),
        ...(character?.state?.unlocked_techniques || []),
    ].filter(Boolean);

    return (
        <div
            className={`wing-char-detail__content wing-char-detail__content--${variant}`}
            aria-busy={statePending || locationPending || undefined}
        >
            <div className="wing-char-detail__identity">
                <CharacterPortrait character={character} worldName={worldName} size={variant === 'modal' ? 'lg' : 'md'} />
                <div className="wing-char-detail__identity-text">
                    <div className="wing-char-detail__name">{character.name}</div>
                    {character.current_location ? (
                        <AnalystPendingMark
                            pending={locationPending}
                            hideValueWhenPending
                            className="wing-char-detail__location"
                        >
                            <TruncText
                                as="span"
                                titleText={character.current_location_display || character.current_location}
                            >
                                {character.current_location_display || character.current_location}
                            </TruncText>
                        </AnalystPendingMark>
                    ) : null}
                    {isPlayer ? <span className="wing-char-detail__you">You</span> : null}
                </div>
            </div>

            {sandboxOn && sandboxGoal ? (
                <DetailSection title="Goal">
                    <p className="wing-char-detail__body">{sandboxGoal}</p>
                </DetailSection>
            ) : null}

            {godMode && godEdit ? (
                <DetailSection title="Mood">
                    <CustomSelect
                        value={character.mood || 'calm'}
                        options={GOD_MOOD_OPTIONS}
                        onChange={(next) => godEdit([{ op: 'mood', entity: character.name, value: next }])}
                        aria-label={`${character.name} mood`}
                    />
                </DetailSection>
            ) : character.mood ? (
                <DetailSection title="Mood">
                    <span className="cc-chip">{character.mood}</span>
                </DetailSection>
            ) : null}

            {resourceConfig?.length > 0 ? (
                <DetailSection title="Vitals">
                    <div className="wing-char-detail__vitals">
                        {resourceConfig.map((res) => {
                            const current = stats[res.key];
                            const max = stats[res.max_key];
                            if (current === undefined || max === undefined) return null;
                            return (
                                <SegmentedMeter
                                    key={res.key}
                                    label={res.display}
                                    current={current}
                                    max={max}
                                    color={res.color}
                                    statKey={res.key}
                                    onCommit={handleStat}
                                    godMode={godMode}
                                    dense
                                />
                            );
                        })}
                    </div>
                </DetailSection>
            ) : null}

            <DetailSection title="Inventory">
                <div className={analystPendingSurfaceClass(statePending)}>
                    <InventoryGrid items={invList} maxVisible={variant === 'modal' ? 24 : 12} />
                </div>
            </DetailSection>

            {showCooldowns && cdEntries.length > 0 ? (
                <DetailSection title="Cooldowns">
                    <ul className="wing-char-detail__list">
                        {cdEntries.map(([tech, turns]) => (
                            <li key={tech}>
                                <span>{tech}</span>
                                <span className="wing-char-detail__meta">{turns} turns</span>
                            </li>
                        ))}
                    </ul>
                </DetailSection>
            ) : null}

            {showStatusEffects ? (
                <DetailSection title="Status">
                    <div className={analystPendingSurfaceClass(statePending)}>
                    {statusList.length > 0 ? (
                        <StatusEffectsGrid items={statusList} maxVisible={24} emptyLabel="" />
                    ) : (
                        <p className="wing-char-detail__muted">None</p>
                    )}
                    </div>
                </DetailSection>
            ) : null}

            {textFields.map(([label, key]) => {
                const text = String(character?.[key] || '').trim();
                if (!text) return null;
                return (
                    <DetailSection key={key} title={label}>
                        <p className="wing-char-detail__body">{text}</p>
                    </DetailSection>
                );
            })}

            {variant === 'modal' && techniques.length > 0 ? (
                <DetailSection title="Techniques">
                    <ul className="wing-char-detail__tags">
                        {techniques.map((t) => (
                            <li key={t}>{t}</li>
                        ))}
                    </ul>
                </DetailSection>
            ) : null}

            <DetailSection title="Relationships">
                <div className={analystPendingSurfaceClass(statePending)}>
                    <SceneSocialWeb
                        refreshKey={refreshKey}
                        subjectName={character.name}
                        character={character}
                        variant={variant}
                    />
                </div>
                {godMode && godEdit ? (
                    <GodRelationForm subject={character.name} godEdit={godEdit} />
                ) : null}
            </DetailSection>

            {Array.isArray(character.visible_secrets) && character.visible_secrets.length > 0 ? (
                <DetailSection title="Known secrets">
                    <ul className="wing-char-detail__list">
                        {character.visible_secrets.map((secret) => (
                            <li key={secret.id || secret.body}>
                                <span className="wing-char-detail__body">{secret.body}</span>
                            </li>
                        ))}
                    </ul>
                </DetailSection>
            ) : null}
        </div>
    );
}
