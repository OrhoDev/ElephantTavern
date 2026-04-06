import { useRef, useEffect, useState } from 'react';

const CONDITION_ICON_MAP = {
    bleeding: { label: 'Bleeding', color: '#ff5a5a', d: 'M12 2C9 6 6 8.8 6 12a6 6 0 1012 0c0-3.2-3-6-6-10z' },
    burning: { label: 'Burning', color: '#ff8a3d', d: 'M12 2c1 3-1 4.6-2 6.2C8.8 9.5 8 10.8 8 12.5A4 4 0 0012 16a4 4 0 004-3.5c0-2-1.4-3.4-2.8-4.7C11.8 6.5 11 5 12 2z' },
    stunned: { label: 'Stunned', color: '#ffd166', d: 'M12 2l1.5 4L18 7l-3 3 .8 4L12 12l-3.8 2 .8-4-3-3 4.5-1z' },
    poisoned: { label: 'Poisoned', color: '#6bdc7d', d: 'M7 3h10v2h-1v3.5a4.5 4.5 0 01-1.3 3.2L12 14l-2.7-2.3A4.5 4.5 0 018 8.5V5H7z' },
    incapacitated: { label: 'Incapacitated', color: '#a4a9b2', d: 'M4 4l16 16-1.4 1.4-16-16zM12 5a7 7 0 017 7 7 7 0 01-.8 3.3l-9.5-9.5A7 7 0 0112 5zM5.8 8.7l9.5 9.5A7 7 0 015 12a7 7 0 01.8-3.3z' },
    frozen: { label: 'Frozen', color: '#8ad8ff', d: 'M11 2h2v4l3-2 1 1-3 2 3 2-1 1-3-2v4h4v2h-4l3 2-1 1-3-2v4h-2v-4l-3 2-1-1 3-2H7v-2h4V8l-3 2-1-1 3-2-3-2 1-1 3 2z' },
};

function ConditionIcon({ name }) {
    const key = String(name || '').toLowerCase();
    const icon = CONDITION_ICON_MAP[key] || { label: name, color: '#c4c4c4', d: 'M12 3l9 16H3z' };
    return (
        <span className="cc-cond-icon" title={icon.label} aria-label={icon.label}>
            <svg viewBox="0 0 24 24" width="12" height="12" role="img">
                <path d={icon.d} fill={icon.color} />
            </svg>
        </span>
    );
}

function SegmentedMeter({ label, current, max, color, segments = 10, statKey, onCommit, godMode }) {
    const safeMax = Math.max(1, Number(max || 1));
    const now = Math.max(0, Math.min(safeMax, Number(current || 0)));
    const [displayValue, setDisplayValue] = useState(now);
    const [phantomValue, setPhantomValue] = useState(now);
    const [editing, setEditing] = useState(false);
    const [draft, setDraft] = useState(String(now));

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
        <div className="seg-wrap">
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
                    <span
                        className={`seg-val ${godMode && onCommit && statKey ? 'seg-val--editable' : ''}`}
                        onClick={() => godMode && onCommit && statKey && setEditing(true)}
                        title={godMode && onCommit ? 'Click to edit (source of truth)' : undefined}
                        role={godMode && onCommit ? 'button' : undefined}
                    >
                        {displayValue}/{safeMax}
                    </span>
                )}
            </div>
            <div className="seg-track">
                {Array.from({ length: segments }).map((_, idx) => {
                    const threshold = ((idx + 1) / segments) * safeMax;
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

export default function CharacterCard({ character, resourceConfig, showCooldowns, showStatusEffects, index, onPatch, godMode, userCharacterName }) {
    const stats = character.state?.stats || {};
    const cooldowns = character.state?.cooldowns || {};
    const statusEffects = character.state?.status_effects || {};
    const conditions = character.state?.conditions || [];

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

    const cdEntries = Object.entries(cooldowns);
    const seEntries = Object.entries(statusEffects);
    const statusBadges = [
        ...conditions.map((c) => ({ name: c, turns: null })),
        ...seEntries.map(([effect, turns]) => ({ name: effect, turns })),
    ];

    const isUser = userCharacterName && character.name?.toLowerCase() === String(userCharacterName).toLowerCase();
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

    return (
        <div className={`char-card asl ${damaged ? 'char-card-hit' : ''}`} style={{ animationDelay: `${index * .06}s` }}>
            <div className="cc-name-row">
                <div className={`cc-portrait ${damaged ? 'cc-portrait-hit' : ''}`}>{character.name?.[0] || '?'}</div>
                <div className="cc-name-wrap">
                    <div className="cc-name">{character.name}</div>
                    <div className="cc-icon-row">
                        {statusBadges.length > 0 ? statusBadges.map((s, i) => (
                            <span key={`${s.name}-${i}`} className="cc-icon-badge">
                                <ConditionIcon name={s.name} />
                                <span className="cc-icon-text">{s.name}{s.turns ? ` ${s.turns}T` : ''}</span>
                            </span>
                        )) : <span className="hud-ok">nominal</span>}
                    </div>
                </div>
            </div>

            {/* Segmented Vitals with phantom trailing blocks */}
            {resourceConfig && resourceConfig.length > 0 && (
                <div className="cc-resources">
                    {resourceConfig.map(res => {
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
                            />
                        );
                    })}
                </div>
            )}

            {godMode && onPatch && !isUser && (
                <div className="cc-god-row">
                    <button type="button" className="cc-presence-off" onClick={handlePresenceOff} title="Remove from active scene (engine truth)">
                        Leave scene
                    </button>
                </div>
            )}

            {/* Cooldowns */}
            {showCooldowns && (
                <div className="cc-section">
                    <span className="cc-section-label">Cooldowns</span>
                    {cdEntries.length > 0 ? (
                        <div className="cc-cd-list">
                            {cdEntries.map(([tech, turns]) => (
                                <div key={tech} className="cc-cd-item">
                                    <span className="cc-cd-name">{tech}</span>
                                    <span className="cc-cd-turns">{turns}T</span>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <span className="cc-none">None</span>
                    )}
                </div>
            )}

            {/* Status Effects */}
            {showStatusEffects && (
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
