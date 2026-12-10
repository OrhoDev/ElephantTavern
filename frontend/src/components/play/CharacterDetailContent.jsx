import { useEffect, useRef, useState } from 'react';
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
import { GOD_VALENCE_OPTIONS } from '../../constants/godMoods';
import { API_BASE } from '../../utils/apiBase';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';

const TEXT_FIELDS = [
    ['Appearance', 'appearance'],
    ['Personality', 'personality'],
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
            <div className="et-god-row et-god-row--wrap">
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
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    disabled={!target.trim()}
                    onClick={() => godEdit([{
                        op: 'relation_clear',
                        subject,
                        object: target.trim(),
                        predicate: predicate.trim() || 'related',
                    }])}
                >
                    Clear edge
                </GhostButton>
            </div>
        </div>
    );
}

function GodInventoryForm({ subject, godEdit }) {
    const [itemId, setItemId] = useState('');
    const [qty, setQty] = useState('1');
    if (!godEdit) return null;
    const token = itemId.trim().toLowerCase().replace(/\s+/g, '_');
    return (
        <div className="et-god-row et-god-row--wrap">
            <input
                className="et-studio-input"
                value={itemId}
                onChange={(e) => setItemId(e.target.value)}
                placeholder="Item id or name"
                aria-label="Item id"
            />
            <input
                className="et-studio-input et-studio-input--narrow"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                placeholder="Qty"
                aria-label="Quantity"
            />
            <GhostButton
                type="button"
                className="et-btn--sm"
                disabled={!token}
                onClick={() => {
                    godEdit([{
                        op: 'attribute',
                        entity: subject,
                        key: `inventory.${token}`,
                        value: Math.max(1, Number(qty) || 1),
                    }]);
                    setItemId('');
                }}
            >
                Add
            </GhostButton>
        </div>
    );
}

function GodStatusForm({ subject, godEdit }) {
    const [condition, setCondition] = useState('');
    if (!godEdit) return null;
    return (
        <div className="et-god-row et-god-row--wrap">
            <input
                className="et-studio-input"
                value={condition}
                onChange={(e) => setCondition(e.target.value)}
                placeholder="Condition name"
                aria-label="Condition"
            />
            <GhostButton
                type="button"
                className="et-btn--sm"
                disabled={!condition.trim()}
                onClick={() => {
                    godEdit([{
                        op: 'attribute',
                        entity: subject,
                        key: 'status.condition',
                        value: condition.trim(),
                    }]);
                    setCondition('');
                }}
            >
                Add
            </GhostButton>
        </div>
    );
}

function GodCooldownForm({ subject, godEdit }) {
    const [tech, setTech] = useState('');
    const [turns, setTurns] = useState('1');
    if (!godEdit) return null;
    return (
        <div className="et-god-row et-god-row--wrap">
            <input
                className="et-studio-input"
                value={tech}
                onChange={(e) => setTech(e.target.value)}
                placeholder="Technique id"
                aria-label="Cooldown technique"
            />
            <input
                className="et-studio-input et-studio-input--narrow"
                value={turns}
                onChange={(e) => setTurns(e.target.value)}
                placeholder="Turns"
                aria-label="Cooldown turns"
            />
            <GhostButton
                type="button"
                className="et-btn--sm"
                disabled={!tech.trim()}
                onClick={() => {
                    godEdit([{
                        op: 'cooldown',
                        entity: subject,
                        technique: tech.trim(),
                        turns: Math.max(0, Number(turns) || 0),
                    }]);
                    setTech('');
                }}
            >
                Set
            </GhostButton>
        </div>
    );
}

function GodTechniqueForm({ subject, godEdit }) {
    const [tech, setTech] = useState('');
    if (!godEdit) return null;
    return (
        <div className="et-god-row et-god-row--wrap">
            <input
                className="et-studio-input"
                value={tech}
                onChange={(e) => setTech(e.target.value)}
                placeholder="Technique id"
                aria-label="Unlock technique"
            />
            <GhostButton
                type="button"
                className="et-btn--sm"
                disabled={!tech.trim()}
                onClick={() => {
                    godEdit([{
                        op: 'attribute',
                        entity: subject,
                        key: `technique.${tech.trim()}.unlock`,
                        value: true,
                    }]);
                    setTech('');
                }}
            >
                Unlock
            </GhostButton>
        </div>
    );
}

function GodSecretForm({ subject, godEdit }) {
    const [secretId, setSecretId] = useState('');
    if (!godEdit) return null;
    return (
        <div className="et-god-row et-god-row--wrap">
            <input
                className="et-studio-input"
                value={secretId}
                onChange={(e) => setSecretId(e.target.value)}
                placeholder="Secret id"
                aria-label="Secret id"
            />
            <GhostButton
                type="button"
                className="et-btn--sm"
                disabled={!secretId.trim()}
                onClick={() => {
                    godEdit([{
                        op: 'secret',
                        action: 'discover',
                        secret_id: secretId.trim(),
                        audience: subject,
                    }]);
                    setSecretId('');
                }}
            >
                Discover
            </GhostButton>
        </div>
    );
}

function GodKnowledgeForm({ subject, godEdit, knowledge = [], loadError = '', onRetry }) {
    const [topic, setTopic] = useState('');
    const [value, setValue] = useState('');
    if (!godEdit) return null;
    return (
        <div className="et-god-stack">
            {loadError ? (
                <div role="alert">
                    <p className="wing-char-detail__muted">{loadError}</p>
                    {onRetry ? (
                        <GhostButton type="button" className="et-btn--sm" onClick={onRetry}>
                            Retry
                        </GhostButton>
                    ) : null}
                </div>
            ) : null}
            {knowledge.length > 0 ? (
                <ul className="wing-char-detail__list">
                    {knowledge.map((row) => (
                        <li key={row.key}>
                            <span>{row.topic}</span>
                            <span className="wing-char-detail__meta">{row.value}</span>
                        </li>
                    ))}
                </ul>
            ) : loadError ? null : (
                <p className="wing-char-detail__muted">No knowledge attrs</p>
            )}
            <div className="et-god-row et-god-row--wrap">
                <input
                    className="et-studio-input"
                    value={topic}
                    onChange={(e) => setTopic(e.target.value)}
                    placeholder="Topic"
                    aria-label="Knowledge topic"
                />
                <input
                    className="et-studio-input"
                    value={value}
                    onChange={(e) => setValue(e.target.value)}
                    placeholder="What they know"
                    aria-label="Knowledge value"
                />
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    disabled={!topic.trim()}
                    onClick={() => {
                        const t = topic.trim().toLowerCase().replace(/\s+/g, '_');
                        godEdit([{
                            op: 'attribute',
                            entity: subject,
                            key: `knowledge.${t}`,
                            value: value.trim() || true,
                        }]);
                        setTopic('');
                        setValue('');
                    }}
                >
                    Set
                </GhostButton>
            </div>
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
    const [knowledgeRows, setKnowledgeRows] = useState([]);
    const [knowledgeError, setKnowledgeError] = useState('');
    const [knowledgeReload, setKnowledgeReload] = useState(0);
    const knowledgeForRef = useRef('');
    const sandboxOn = !!directStatEdit;
    const godMode = sandboxOn && !!(patchCharacter || godEdit);
    const characterName = character?.name || '';

    useEffect(() => {
        if (!sandboxOn || !characterName) {
            knowledgeForRef.current = '';
            setSandboxGoal('');
            setKnowledgeRows([]);
            setKnowledgeError('');
            return undefined;
        }
        if (knowledgeForRef.current !== characterName) {
            knowledgeForRef.current = characterName;
            setSandboxGoal('');
            setKnowledgeRows([]);
            setKnowledgeError('');
        }
        let cancelled = false;
        (async () => {
            try {
                const res = await fetch(`${API_BASE}/api/god/state`);
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    if (!cancelled) {
                        setKnowledgeError(errorFromResponseBody(data, res.status) || 'Could not load knowledge');
                    }
                    return;
                }
                const agendas = data.god?.agendas || data.agendas || [];
                const roster = data.god?.characters || [];
                const row = roster.find(
                    (c) => String(c?.name || '').toLowerCase() === characterName.toLowerCase(),
                );
                const attrs = row?.attributes && typeof row.attributes === 'object' ? row.attributes : {};
                const knowledge = Object.entries(attrs)
                    .filter(([k]) => String(k).startsWith('knowledge.'))
                    .map(([k, v]) => ({
                        key: k,
                        topic: String(k).slice('knowledge.'.length),
                        value: typeof v === 'object' ? JSON.stringify(v) : String(v ?? ''),
                    }));
                if (!cancelled) {
                    setKnowledgeError('');
                    setSandboxGoal(topUnresolvedGoal(agendas, characterName));
                    setKnowledgeRows(knowledge);
                }
            } catch (err) {
                if (!cancelled) setKnowledgeError(describeApiError(err, 'Could not load knowledge'));
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [sandboxOn, characterName, refreshKey, knowledgeReload]);

    if (!character) return null;
    const cdEntries = Object.entries(cooldowns || {});

    const handleStat = (key, value) => {
        if (!patchCharacter) return;
        const payload = { name: character.name };
        if (key === 'hp') payload.hp = value;
        if (key === 'energy') payload.energy = value;
        if (key === 'max_hp') payload.max_hp = value;
        if (key === 'max_energy') payload.max_energy = value;
        patchCharacter(payload);
    };

    const runGodEdit = async (ops) => {
        if (!godEdit) return null;
        const data = await godEdit(ops);
        const roster = data?.god?.characters || [];
        const row = roster.find(
            (c) => String(c?.name || '').toLowerCase() === characterName.toLowerCase(),
        );
        const attrs = row?.attributes && typeof row.attributes === 'object' ? row.attributes : {};
        setKnowledgeRows(
            Object.entries(attrs)
                .filter(([k]) => String(k).startsWith('knowledge.'))
                .map(([k, v]) => ({
                    key: k,
                    topic: String(k).slice('knowledge.'.length),
                    value: typeof v === 'object' ? JSON.stringify(v) : String(v ?? ''),
                })),
        );
        return data;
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

            {resourceConfig?.length > 0 ? (
                <DetailSection title="Vitals">
                    <div className="wing-char-detail__vitals">
                        {resourceConfig.map((res) => {
                            const current = stats[res.key];
                            const max = stats[res.max_key];
                            if (current === undefined || max === undefined) return null;
                            return (
                                <div key={res.key} className="wing-char-detail__vital-block">
                                    <SegmentedMeter
                                        label={res.display}
                                        current={current}
                                        max={max}
                                        color={res.color}
                                        statKey={res.key}
                                        onCommit={handleStat}
                                        godMode={godMode}
                                        dense
                                    />
                                    {godMode && res.max_key ? (
                                        <div className="et-god-row et-god-row--wrap">
                                            <span className="wing-char-detail__meta">Max</span>
                                            <input
                                                className="et-studio-input et-studio-input--narrow"
                                                defaultValue={String(max)}
                                                aria-label={`${res.display} max`}
                                                onBlur={(e) => {
                                                    const n = parseInt(e.target.value, 10);
                                                    if (!Number.isNaN(n)) handleStat(res.max_key, n);
                                                }}
                                            />
                                        </div>
                                    ) : null}
                                </div>
                            );
                        })}
                    </div>
                </DetailSection>
            ) : null}

            <DetailSection title="Inventory">
                <div className={analystPendingSurfaceClass(statePending)}>
                    <InventoryGrid
                        items={invList}
                        maxVisible={variant === 'modal' ? 24 : 12}
                        onRemove={godMode && godEdit ? (it) => {
                            const id = String(it?.id || it?.name || '').trim();
                            if (!id) return;
                            runGodEdit([{
                                op: 'attribute',
                                entity: character.name,
                                key: `inventory.${id}`,
                                value: 0,
                            }]);
                        } : null}
                    />
                </div>
                {godMode && godEdit ? (
                    <GodInventoryForm subject={character.name} godEdit={runGodEdit} />
                ) : null}
            </DetailSection>

            {(showCooldowns && (cdEntries.length > 0 || (godMode && godEdit))) ? (
                <DetailSection title="Cooldowns">
                    {cdEntries.length > 0 ? (
                        <ul className="wing-char-detail__list">
                            {cdEntries.map(([tech, turns]) => (
                                <li key={tech}>
                                    <span>{tech}</span>
                                    <span className="wing-char-detail__meta">{turns} turns</span>
                                    {godMode && godEdit ? (
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            onClick={() => runGodEdit([{
                                                op: 'cooldown',
                                                entity: character.name,
                                                technique: tech,
                                                clear: true,
                                            }])}
                                        >
                                            Clear
                                        </GhostButton>
                                    ) : null}
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="wing-char-detail__muted">None</p>
                    )}
                    {godMode && godEdit ? (
                        <GodCooldownForm subject={character.name} godEdit={runGodEdit} />
                    ) : null}
                </DetailSection>
            ) : null}

            {showStatusEffects ? (
                <DetailSection title="Status">
                    <div className={analystPendingSurfaceClass(statePending)}>
                    {statusList.length > 0 ? (
                        <StatusEffectsGrid
                            items={statusList}
                            maxVisible={24}
                            emptyLabel=""
                            onRemove={godMode && godEdit ? (it) => {
                                const name = String(it?.id || it?.name || it?.label || '').trim();
                                if (!name) return;
                                runGodEdit([{
                                    op: 'attribute',
                                    entity: character.name,
                                    key: 'status.condition',
                                    value: `clear:${name}`,
                                }]);
                            } : null}
                        />
                    ) : (
                        <p className="wing-char-detail__muted">None</p>
                    )}
                    </div>
                    {godMode && godEdit ? (
                        <GodStatusForm subject={character.name} godEdit={runGodEdit} />
                    ) : null}
                </DetailSection>
            ) : null}

            {godMode && godEdit ? (
                <DetailSection title="Knowledge">
                    <GodKnowledgeForm
                        subject={character.name}
                        godEdit={runGodEdit}
                        knowledge={knowledgeRows}
                        loadError={knowledgeError}
                        onRetry={() => setKnowledgeReload((n) => n + 1)}
                    />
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

            {(techniques.length > 0 || (godMode && godEdit)) ? (
                <DetailSection title="Techniques">
                    {techniques.length > 0 ? (
                        <ul className="wing-char-detail__tags">
                            {techniques.map((t) => (
                                <li key={t}>
                                    {t}
                                    {godMode && godEdit ? (
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            onClick={() => runGodEdit([{
                                                op: 'attribute',
                                                entity: character.name,
                                                key: `technique.${String(t).trim()}.unlock`,
                                                value: false,
                                            }])}
                                        >
                                            Revoke
                                        </GhostButton>
                                    ) : null}
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="wing-char-detail__muted">None</p>
                    )}
                    {godMode && godEdit ? (
                        <GodTechniqueForm subject={character.name} godEdit={runGodEdit} />
                    ) : null}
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
                    <GodRelationForm subject={character.name} godEdit={runGodEdit} />
                ) : null}
            </DetailSection>

            {(Array.isArray(character.visible_secrets) && character.visible_secrets.length > 0)
                || (godMode && godEdit) ? (
                <DetailSection title="Known secrets">
                    {Array.isArray(character.visible_secrets) && character.visible_secrets.length > 0 ? (
                        <ul className="wing-char-detail__list">
                            {character.visible_secrets.map((secret) => (
                                <li key={secret.id || secret.body}>
                                    <span className="wing-char-detail__body">{secret.body}</span>
                                    {godMode && godEdit && secret.id ? (
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            onClick={() => runGodEdit([{
                                                op: 'secret',
                                                action: 'revoke',
                                                secret_id: secret.id,
                                                audience: character.name,
                                            }])}
                                        >
                                            Revoke
                                        </GhostButton>
                                    ) : null}
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="wing-char-detail__muted">None</p>
                    )}
                    {godMode && godEdit ? (
                        <GodSecretForm subject={character.name} godEdit={runGodEdit} />
                    ) : null}
                </DetailSection>
            ) : null}
        </div>
    );
}
