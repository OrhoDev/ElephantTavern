import SceneSocialWeb from './SceneSocialWeb';
import TruncText from '../ui/TruncText';
import {
    CharacterPortrait,
    InventoryGrid,
    StatusEffectsGrid,
    SegmentedMeter,
    useCharacterSheet,
} from '../hud/characterSheetUi';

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

function DetailSection({ title, children }) {
    if (!children) return null;
    return (
        <section className="wing-char-detail__section">
            <h3 className="wing-char-detail__title">{title}</h3>
            {children}
        </section>
    );
}

export default function CharacterDetailContent({
    character,
    isPlayer = false,
    worldName = '',
    resourceConfig = [],
    showCooldowns = true,
    showStatusEffects = true,
    patchCharacter,
    directStatEdit,
    systemMath = null,
    refreshKey = 0,
    variant = 'panel',
}) {
    const { stats, cooldowns, statusList, invList } = useCharacterSheet(character, systemMath);
    if (!character) return null;
    const cdEntries = Object.entries(cooldowns || {});
    const godMode = !!directStatEdit && !!patchCharacter;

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
        <div className={`wing-char-detail__content wing-char-detail__content--${variant}`}>
            <div className="wing-char-detail__identity">
                <CharacterPortrait character={character} worldName={worldName} size={variant === 'modal' ? 'lg' : 'md'} />
                <div className="wing-char-detail__identity-text">
                    <div className="wing-char-detail__name">{character.name}</div>
                    {character.current_location ? (
                        <TruncText
                            as="div"
                            className="wing-char-detail__location"
                            titleText={character.current_location_display || character.current_location}
                        >
                            {character.current_location_display || character.current_location}
                        </TruncText>
                    ) : null}
                    {isPlayer ? <span className="wing-char-detail__you">You</span> : null}
                </div>
            </div>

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
                <InventoryGrid items={invList} maxVisible={variant === 'modal' ? 24 : 12} />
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
                    {statusList.length > 0 ? (
                        <StatusEffectsGrid items={statusList} maxVisible={24} emptyLabel="" />
                    ) : (
                        <p className="wing-char-detail__muted">None</p>
                    )}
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
                <SceneSocialWeb
                    refreshKey={refreshKey}
                    subjectName={character.name}
                    character={character}
                    variant={variant}
                />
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
