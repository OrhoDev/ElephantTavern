import { useRef, useEffect, useState, useMemo } from 'react';
import InteractiveItem from '../ui/InteractiveItem';
import GhostButton from '../ui/GhostButton';

function compactPreviewLine(character) {
    const raw = [character?.appearance, character?.personality, character?.psychology_and_rp]
        .map((s) => String(s || '').trim())
        .find(Boolean);
    if (!raw) return null;
    const one = raw.replace(/\s+/g, ' ');
    return one.length > 80 ? `${one.slice(0, 77)}…` : one;
}

function SegmentedMeter({ label, current, max, color, segments = 10, statKey, onCommit, godMode, dense }) {
    const safeMax = Math.max(1, Number(max || 1));
    const now = Math.max(0, Math.min(safeMax, Number(current || 0)));
    const [displayValue, setDisplayValue] = useState(now);
    const [phantomValue, setPhantomValue] = useState(now);
    const [editing, setEditing] = useState(false);
    const [draft, setDraft] = useState(String(now));
    const nSeg = dense ? 8 : segments;

    useEffect(() => {
        if (now < displayValue) {
            const previous = displayValue;
            setDisplayValue(now);
            setPhantomValue(previous);
            const timer = setTimeout(() => setPhantomValue(now), 500);
            return () => clearTimeout(timer);
        }
        setDisplayValue(now);
        setPhantomValue(now);
    }, [now]);

    useEffect(() => {
        setDraft(String(displayValue));
    }, [displayValue, editing]);

    const submitDraft = () => {
        const n = parseInt(draft, 10);
        if (Number.isNaN(n) || !onCommit || !statKey) {
            setEditing(false);
            return;
        }
        onCommit(statKey, Math.max(0, Math.min(safeMax, n)));
        setEditing(false);
    };

    return (
        <div className={`seg-wrap ${dense ? 'seg-wrap--dense' : ''}`}>
            <div className="seg-head">
                <span className="seg-label">{label}</span>
                {editing && godMode ? (
                    <input
                        className="seg-input"
                        value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        onBlur={submitDraft}
                        onKeyDown={(e) => {
                            if (e.key === 'Enter') submitDraft();
                            if (e.key === 'Escape') setEditing(false);
                        }}
                        autoFocus
                        aria-label={`Edit ${label}`}
                    />
                ) : (
                    <InteractiveItem
                        className={`seg-val ${godMode && onCommit && statKey ? 'seg-val--editable' : ''}`}
                        onClick={() => godMode && onCommit && statKey && setEditing(true)}
                        title={godMode && onCommit ? 'Click to edit (source of truth)' : undefined}
                        disabled={!(godMode && onCommit && statKey)}
                    >
                        {displayValue}/{safeMax}
                    </InteractiveItem>
                )}
            </div>
            <div className={`seg-track ${dense ? `seg-track--${nSeg}` : ''}`}>
                {Array.from({ length: nSeg }).map((_, idx) => {
                    const threshold = ((idx + 1) / nSeg) * safeMax;
                    const filled = displayValue >= threshold;
                    const phantom = !filled && phantomValue >= threshold;
                    return (
                        <span
                            key={`${label}-${idx}`}
                            className={`seg-cell ${filled ? 'is-on' : ''} ${phantom ? 'is-phantom' : ''}`}
                            style={filled ? { backgroundColor: color } : undefined}
                        />
                    );
                })}
            </div>
        </div>
    );
}

export default function CharacterCard({
    character,
    resourceConfig,
    showCooldowns = true,
    showStatusEffects = true,
    index = 0,
    onPatch,
    godMode,
    userCharacterName,
    /** Compact roster / player card: name, portrait, bars, cooldowns only */
    compact = false,
    /** @deprecated use compact */
    sceneDrawer = false,
}) {
    const stats = character.state?.stats || {};
    const cooldowns = character.state?.cooldowns || {};
    const statusEffects = character.state?.status_effects || {};
    const cdEntries = Object.entries(cooldowns);
    const seEntries = Object.entries(statusEffects);

    const isCompact = compact || sceneDrawer;
    const isUser = userCharacterName && character.name?.toLowerCase() === String(userCharacterName).toLowerCase();
    const previewLine = useMemo(() => compactPreviewLine(character), [character]);

    const prevHpRef = useRef(stats.hp);
    const [damaged, setDamaged] = useState(false);

    useEffect(() => {
        if (prevHpRef.current !== undefined && stats.hp < prevHpRef.current) {
            setDamaged(true);
            const timer = setTimeout(() => setDamaged(false), 500);
            return () => clearTimeout(timer);
        }
        prevHpRef.current = stats.hp;
    }, [stats.hp]);

    const handleStat = (key, value) => {
        if (!onPatch) return;
        const payload = { name: character.name };
        if (key === 'hp') payload.hp = value;
        if (key === 'energy') payload.energy = value;
        onPatch(payload);
    };

    const handlePresenceOff = () => {
        if (!onPatch || isUser) return;
        onPatch({ name: character.name, present: false });
    };

    const portraitUrl = typeof character.portrait === 'string' && /^https?:\/\//i.test(character.portrait.trim())
        ? character.portrait.trim()
        : null;

    return (
        <div
            className={`char-card asl ${damaged ? 'char-card-hit' : ''} ${isCompact ? 'char-card--compact' : ''}`}
            style={isCompact ? undefined : { animationDelay: `${index * 0.06}s` }}
        >
            <div className={`cc-name-row ${isCompact ? 'cc-name-row--compact' : ''}`}>
                <div className={`cc-portrait ${damaged ? 'cc-portrait-hit' : ''} ${isCompact ? 'cc-portrait--compact' : ''}`}>
                    {portraitUrl ? (
                        <img src={portraitUrl} alt="" className="cc-portrait-img" />
                    ) : (
                        character.name?.[0] || '?'
                    )}
                </div>
                <div className="cc-name-wrap">
                    <div className={`cc-name ${isCompact ? 'cc-name--compact' : ''}`}>{character.name}</div>
                    {previewLine ? <div className="cc-preview" title={previewLine}>{previewLine}</div> : null}
                </div>
            </div>

            {resourceConfig && resourceConfig.length > 0 && (
                <div className={`cc-resources ${isCompact ? 'cc-resources--compact' : ''}`}>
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
                                godMode={godMode && !!onPatch}
                                dense={isCompact}
                            />
                        );
                    })}
                </div>
            )}

            {godMode && onPatch && !isUser && (
                <div className="cc-god-row">
                    <GhostButton
                        type="button"
                        className="cc-presence-off"
                        onClick={handlePresenceOff}
                        title="Remove from active scene (engine truth)"
                    >
                        Leave scene
                    </GhostButton>
                </div>
            )}

            {showCooldowns && (
                <div className={`cc-section ${isCompact ? 'cc-section--compact' : ''}`}>
                    {!isCompact && <span className="cc-section-label">Cooldowns</span>}
                    {cdEntries.length > 0 ? (
                        <div className={`cc-cd-list ${isCompact ? 'cc-cd-list--compact' : ''}`}>
                            {cdEntries.map(([tech, turns]) => (
                                <div key={tech} className="cc-cd-item">
                                    <span className="cc-cd-name">{tech}</span>
                                    <span className="cc-cd-turns">{turns}T</span>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <span className="cc-none">{isCompact ? '—' : 'None'}</span>
                    )}
                </div>
            )}

            {!isCompact && showStatusEffects && (
                <div className="cc-section">
                    <span className="cc-section-label">Status</span>
                    {seEntries.length > 0 ? (
                        <div className="cc-status-list">
                            {seEntries.map(([effect, turns]) => (
                                <span key={effect} className="cc-status-badge">
                                    {effect} <em>{turns}T</em>
                                </span>
                            ))}
                        </div>
                    ) : (
                        <span className="cc-none">None</span>
                    )}
                </div>
            )}
        </div>
    );
}
