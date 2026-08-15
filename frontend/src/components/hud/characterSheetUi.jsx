import { useEffect, useState } from 'react';
import ItemHoverTip from './ItemHoverTip';
import InteractiveItem from '../ui/InteractiveItem';
import {
    inventoryItemImageUrl,
    inventoryItemInitial,
    inventoryItemTooltip,
    normalizeInventoryList,
} from './inventoryUi';
import {
    statusEffectImageUrl,
    statusEffectInitial,
    statusEffectTooltip,
    normalizeStatusEffects,
} from '../../utils/statusUi';
import { resolvePortraitUrl } from '../../utils/portraitUrl';
import { API_BASE } from '../../utils/apiBase';
import { LibraryGlyph } from '../../utils/libraryIcons';

export function statsForDisplay(character, systemMath) {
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

export function SegmentedMeter({
    label,
    current,
    max,
    color,
    segments = 10,
    statKey,
    onCommit,
    godMode,
    dense,
    dimmed = false,
}) {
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
    }, [now, displayValue]);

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
        <div className={`seg-wrap ${dense ? 'seg-wrap--dense' : ''}${dimmed ? ' seg-wrap--dim' : ''}`}>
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
            <div className={`seg-track ${dense ? `seg-track--${nSeg}` : ''}${dimmed ? ' seg-track--dim' : ''}`}>
                {Array.from({ length: nSeg }).map((_, idx) => {
                    const threshold = ((idx + 1) / nSeg) * safeMax;
                    const filled = displayValue >= threshold;
                    const phantom = !filled && phantomValue >= threshold;
                    return (
                        <span
                            key={`${label}-${idx}`}
                            className={`seg-cell ${filled ? 'is-on' : ''} ${phantom ? 'is-phantom' : ''}`}
                            style={
                                filled
                                    ? {
                                          backgroundColor: color,
                                          backgroundImage: `linear-gradient(
                                              135deg,
                                              color-mix(in srgb, ${color} 72%, #000) 0%,
                                              ${color} 48%,
                                              color-mix(in srgb, ${color} 78%, #fff) 100%
                                          )`,
                                          boxShadow: `0 0 6px color-mix(in srgb, ${color} 45%, transparent)`,
                                      }
                                    : undefined
                            }
                        />
                    );
                })}
            </div>
        </div>
    );
}

export function InventoryGrid({ items, maxVisible = 12, emptyLabel = 'No items' }) {
    const list = Array.isArray(items) ? items : [];
    if (!list.length) {
        if (!emptyLabel) return null;
        return <p className="wing-char-detail__muted">{emptyLabel}</p>;
    }
    const visible = list.slice(0, maxVisible);
    const hidden = list.slice(maxVisible);
    const extra = hidden.length;
    return (
        <div className="cc-inv-grid wing-char-detail__inv" role="list" aria-label="Inventory">
            {visible.map((it) => {
                const q = Number(it?.qty || 1);
                const tip = inventoryItemTooltip(it);
                const key = it?.id || `${tip}-${q}`;
                const img = inventoryItemImageUrl(it);
                const glyph = !img ? String(it?.icon_name || '').trim() : '';
                return (
                    <ItemHoverTip key={key} item={it} ariaLabel={tip} className="cc-inv-slot">
                        <div className="cc-inv-slot-tile">
                            {img ? (
                                <img
                                    src={img}
                                    alt=""
                                    className="cc-inv-slot-img"
                                    onError={(e) => {
                                        e.currentTarget.style.display = 'none';
                                        const fallback = e.currentTarget.nextElementSibling;
                                        if (fallback) fallback.hidden = false;
                                    }}
                                />
                            ) : glyph ? (
                                <span className="cc-inv-slot-glyph" aria-hidden>
                                    <LibraryGlyph iconName={glyph} size={18} />
                                </span>
                            ) : null}
                            <span
                                className="cc-inv-slot-initial"
                                aria-hidden
                                hidden={Boolean(img || glyph)}
                            >
                                {inventoryItemInitial(it)}
                            </span>
                            {q > 1 ? (
                                <span className="cc-inv-slot-badge" aria-hidden>
                                    {q}
                                </span>
                            ) : null}
                        </div>
                    </ItemHoverTip>
                );
            })}
            {extra > 0 ? (
                <ItemHoverTip items={hidden} className="cc-inv-slot cc-inv-slot--more">
                    <div className="cc-inv-slot-tile cc-inv-slot-tile--more">
                        <span className="cc-inv-slot-initial" aria-hidden>
                            +{extra}
                        </span>
                    </div>
                </ItemHoverTip>
            ) : null}
        </div>
    );
}

export function StatusEffectsGrid({ items, maxVisible = 12, emptyLabel = 'None' }) {
    const list = Array.isArray(items) ? items : [];
    if (!list.length) {
        if (!emptyLabel) return null;
        return <p className="wing-char-detail__muted">{emptyLabel}</p>;
    }
    const visible = list.slice(0, maxVisible);
    const hidden = list.slice(maxVisible);
    const extra = hidden.length;
    return (
        <div className="cc-inv-grid cc-status-grid wing-char-detail__inv" role="list" aria-label="Status effects">
            {visible.map((it) => {
                const turns = Number(it?.turns ?? it?.qty ?? 0) || 0;
                const tip = statusEffectTooltip(it);
                const key = it?.id || tip;
                const img = statusEffectImageUrl(it);
                const glyph = !img ? String(it?.icon_name || '').trim() : '';
                return (
                    <ItemHoverTip key={key} item={it} ariaLabel={tip} className="cc-inv-slot cc-status-slot">
                        <div className="cc-inv-slot-tile cc-status-slot-tile">
                            {img ? (
                                <img
                                    src={img}
                                    alt=""
                                    className="cc-inv-slot-img"
                                    onError={(e) => {
                                        e.currentTarget.style.display = 'none';
                                        const fallback = e.currentTarget.nextElementSibling;
                                        if (fallback) fallback.hidden = false;
                                    }}
                                />
                            ) : glyph ? (
                                <span className="cc-inv-slot-glyph" aria-hidden>
                                    <LibraryGlyph iconName={glyph} size={18} />
                                </span>
                            ) : null}
                            <span
                                className="cc-inv-slot-initial"
                                aria-hidden
                                hidden={Boolean(img || glyph)}
                            >
                                {statusEffectInitial(it)}
                            </span>
                            {turns > 0 ? (
                                <span className="cc-inv-slot-badge" aria-hidden>
                                    {turns}
                                </span>
                            ) : null}
                        </div>
                    </ItemHoverTip>
                );
            })}
            {extra > 0 ? (
                <ItemHoverTip items={hidden} className="cc-inv-slot cc-inv-slot--more">
                    <div className="cc-inv-slot-tile cc-inv-slot-tile--more">
                        <span className="cc-inv-slot-initial" aria-hidden>
                            +{extra}
                        </span>
                    </div>
                </ItemHoverTip>
            ) : null}
        </div>
    );
}

export function CharacterPortrait({ character, worldName = '', size = 'md' }) {
    const portraitUrl = resolvePortraitUrl(character?.portrait, API_BASE, worldName) || null;
    const [portraitFailed, setPortraitFailed] = useState(false);
    useEffect(() => {
        setPortraitFailed(false);
    }, [portraitUrl]);
    const portraitInitial = (character?.name || '?')
        .split(/\s+/)
        .map((w) => w[0])
        .join('')
        .slice(0, 2)
        .toUpperCase();
    return (
        <div className={`wing-char-detail__portrait wing-char-detail__portrait--${size}`}>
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
    );
}

export function useCharacterSheet(character, systemMath) {
    const stats = statsForDisplay(character, systemMath);
    const cooldowns = character?.state?.cooldowns || {};
    const statusEffects = character?.state?.status_effects || {};
    const statusList = normalizeStatusEffects(statusEffects);
    const invList = normalizeInventoryList(character);
    return { stats, cooldowns, statusEffects, statusList, invList };
}
