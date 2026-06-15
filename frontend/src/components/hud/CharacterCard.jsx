import { useRef, useEffect, useState, useMemo } from 'react';
import InteractiveItem from '../ui/InteractiveItem';
import GhostButton from '../ui/GhostButton';
import {
    inventoryItemImageUrl,
    inventoryItemInitial,
    inventoryItemTooltip,
    normalizeInventoryList,
} from './inventoryUi';
import { resolvePortraitUrl } from '../../utils/portraitUrl';
import { isPlayerCharacter } from '../../utils/userDisplayName';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://127.0.0.1:8000';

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
                ) : godMode && onCommit && statKey ? (
                    <InteractiveItem
                        className="seg-val seg-val--editable"
                        onClick={() => setEditing(true)}
                        title="Click to edit"
                    >
                        {displayValue}/{safeMax}
                    </InteractiveItem>
                ) : (
                    <span className="seg-val" aria-label={`${label} ${displayValue} of ${safeMax}`}>
                        {displayValue}/{safeMax}
                    </span>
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

function InventoryStrip({ items, maxVisible = 6 }) {
    if (!items?.length) return null;
    const visible = items.slice(0, maxVisible);
    const hidden = items.slice(maxVisible);
    const extra = hidden.length;
    const moreTip =
        extra > 0
            ? hidden.map((it) => inventoryItemTooltip(it)).join('; ')
            : '';
    return (
        <div className="cc-inv-block">
            <span className="cc-inv-title">Items</span>
            <div className="cc-inv-grid" role="list" aria-label="Inventory">
                {visible.map((it) => {
                    const q = Number(it?.qty || 1);
                    const tip = inventoryItemTooltip(it);
                    const key = it?.id || `${tip}-${q}`;
                    const img = inventoryItemImageUrl(it);
                    return (
                        <div
                            key={key}
                            className="cc-inv-slot"
                            role="listitem"
                            tabIndex={0}
                            aria-label={tip}
                        >
                            <div className="cc-inv-slot-tile">
                                {img ? (
                                    <img
                                        src={img}
                                        alt=""
                                        className="cc-inv-slot-img"
                                        onError={(e) => {
                                            e.currentTarget.style.display = 'none';
                                        }}
                                    />
                                ) : (
                                    <span className="cc-inv-slot-initial" aria-hidden>
                                        {inventoryItemInitial(it)}
                                    </span>
                                )}
                                {q > 1 ? (
                                    <span className="cc-inv-slot-badge" aria-hidden>
                                        {q}
                                    </span>
                                ) : null}
                            </div>
                            <span className="cc-inv-tooltip" role="tooltip">
                                {tip}
                            </span>
                        </div>
                    );
                })}
                {extra > 0 ? (
                    <div
                        className="cc-inv-slot cc-inv-slot--more"
                        role="listitem"
                        tabIndex={0}
                        aria-label={`${extra} more item${extra === 1 ? '' : 's'}`}
                    >
                        <div className="cc-inv-slot-tile cc-inv-slot-tile--more">
                            <span className="cc-inv-slot-initial" aria-hidden>
                                +{extra}
                            </span>
                        </div>
                        <span className="cc-inv-tooltip cc-inv-tooltip--wide" role="tooltip">
                            {moreTip}
                        </span>
                    </div>
                ) : null}
            </div>
        </div>
    );
}

function statsForDisplay(character, systemMath) {
    const raw = character?.state?.stats;
    const stats = raw && typeof raw === 'object' ? { ...raw } : {};
    const math = systemMath && typeof systemMath === 'object' ? systemMath : {};
    const hasVitals = Boolean(math.health_stat || math.energy_stat);
    if (!hasVitals) return stats;
    const maxHp = Number(stats.max_hp ?? math.base_max_health ?? 100);
    const maxEnergy = Number(stats.max_energy ?? math.base_max_energy ?? 100);
    return {
        ...stats,
        hp: stats.hp ?? maxHp,
        max_hp: maxHp,
        energy: stats.energy ?? maxEnergy,
        max_energy: maxEnergy,
    };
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
    personaId = '',
    /** Compact roster / player card: name, portrait, bars, cooldowns, inventory */
    compact = false,
    sceneDrawer = false,
    worldName = '',
    showInventory = false,
    showEmptyInventory = false,
    showPreview = true,
    inventoryMaxVisible = 5,
    systemMath = null,
}) {
    const stats = statsForDisplay(character, systemMath);
    const cooldowns = character.state?.cooldowns || {};
    const statusEffects = character.state?.status_effects || {};
    const cdEntries = Object.entries(cooldowns);
    const seEntries = Object.entries(statusEffects);

    const isCompact = compact || sceneDrawer;
    const isUser = isPlayerCharacter(character, {
        userToken: userCharacterName,
        personaId,
    });
    const previewLine = useMemo(() => compactPreviewLine(character), [character]);
    const invList = useMemo(() => normalizeInventoryList(character), [character]);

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

    const portraitUrl = resolvePortraitUrl(character?.portrait, API_BASE, worldName) || null;
    const [portraitFailed, setPortraitFailed] = useState(false);
    useEffect(() => {
        setPortraitFailed(false);
    }, [portraitUrl]);

    const portraitInitial = (character.name || '?')
        .split(/\s+/)
        .map((w) => w[0])
        .join('')
        .slice(0, 2)
        .toUpperCase();

    return (
        <div
            className={`char-card asl ${damaged ? 'char-card-hit' : ''} ${isCompact ? 'char-card--compact' : ''}`}
            style={isCompact ? undefined : { animationDelay: `${index * 0.06}s` }}
        >
            <div className={`cc-name-row ${isCompact ? 'cc-name-row--compact' : ''}`}>
                <div className={`cc-portrait ${damaged ? 'cc-portrait-hit' : ''} ${isCompact ? 'cc-portrait--compact' : ''}`}>
                    {portraitUrl && !portraitFailed ? (
                        <img
                            src={portraitUrl}
                            alt=""
                            className="cc-portrait-img"
                            onError={() => setPortraitFailed(true)}
                        />
                    ) : (
                        portraitInitial
                    )}
                </div>
                <div className="cc-name-wrap">
                    <div className={`cc-name ${isCompact ? 'cc-name--compact' : ''}`}>{character.name}</div>
                    {showPreview && previewLine ? (
                        <div className="cc-preview" title={previewLine}>
                            {previewLine}
                        </div>
                    ) : null}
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
                        title="Remove from scene"
                    >
                        Leave scene
                    </GhostButton>
                </div>
            )}

            {showCooldowns && cdEntries.length > 0 && (
                <div className={`cc-section ${isCompact ? 'cc-section--compact' : ''}`}>
                    {!isCompact && <span className="cc-section-label">Cooldowns</span>}
                    <div className={`cc-cd-list ${isCompact ? 'cc-cd-list--compact' : ''}`}>
                        {cdEntries.map(([tech, turns]) => (
                            <div key={tech} className="cc-cd-item">
                                <span className="cc-cd-name">{tech}</span>
                                <span className="cc-cd-turns">
                                    {turns}
                                    <span className="cc-cd-turns-unit">
                                        {isCompact ? ' tr' : ' turns'}
                                    </span>
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {showInventory && invList.length > 0 && (
                <InventoryStrip items={invList} maxVisible={inventoryMaxVisible} />
            )}
            {showInventory && showEmptyInventory && invList.length === 0 && (
                <p className="cc-inv-empty wing-muted">No items</p>
            )}

            {!isCompact && showStatusEffects && (
                <div className="cc-section">
                    <span className="cc-section-label">Status</span>
                    {seEntries.length > 0 ? (
                        <div className="cc-status-list">
                            {seEntries.map(([effect, turns]) => (
                                <span key={effect} className="cc-status-badge">
                                    {effect} <em>{turns} turns</em>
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
