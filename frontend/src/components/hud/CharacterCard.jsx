import { useRef, useEffect, useState, useMemo } from 'react';
import GhostButton from '../ui/GhostButton';
import { normalizeInventoryList } from './inventoryUi';
import { resolvePortraitUrl } from '../../utils/portraitUrl';
import { isPlayerCharacter } from '../../utils/userDisplayName';
import {
    InventoryGrid,
    SegmentedMeter,
    statsForDisplay,
} from './characterSheetUi';

import { API_BASE } from '../../utils/apiBase';

function compactPreviewLine(character) {
    const raw = [character?.appearance, character?.personality, character?.psychology_and_rp]
        .map((s) => String(s || '').trim())
        .find(Boolean);
    if (!raw) return null;
    const one = raw.replace(/\s+/g, ' ');
    return one.length > 80 ? `${one.slice(0, 77)}…` : one;
}

function InventoryStrip({ items, maxVisible = 6 }) {
    if (!items?.length) return null;
    return (
        <div className="cc-inv-block">
            <span className="cc-inv-title">Items</span>
            <InventoryGrid items={items} maxVisible={maxVisible} emptyLabel="" />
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
    personaId = '',
    /** Compact roster / player card: name, portrait, bars, cooldowns, inventory, status */
    compact = false,
    worldName = '',
    showInventory = true,
    showEmptyInventory = false,
    showPreview = true,
    showLocation = true,
    sceneLocation = '',
    inventoryMaxVisible = 5,
    systemMath = null,
    onSelect = null,
    isSelected = false,
}) {
    const stats = statsForDisplay(character, systemMath);
    const cooldowns = character.state?.cooldowns || {};
    const statusEffects = character.state?.status_effects || {};
    const cdEntries = Object.entries(cooldowns);
    const seEntries = Object.entries(statusEffects);

    const isCompact = compact;
    const isUser = isPlayerCharacter(character, {
        userToken: userCharacterName,
        personaId,
    });
    const previewLine = useMemo(() => compactPreviewLine(character), [character]);
    const invList = useMemo(() => normalizeInventoryList(character), [character]);
    const currentLocation = String(character?.current_location || '').trim();
    const sceneLoc = String(sceneLocation || '').trim();
    const showLocationLine = Boolean(
        showLocation
        && currentLocation
        && (!isUser || (sceneLoc && currentLocation.toLowerCase() !== sceneLoc.toLowerCase())),
    );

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
            className={`char-card asl ${damaged ? 'char-card-hit' : ''} ${isCompact ? 'char-card--compact' : ''}${onSelect ? ' char-card--selectable' : ''}${isSelected ? ' char-card--selected' : ''}`}
            style={isCompact ? undefined : { animationDelay: `${index * 0.06}s` }}
            role={onSelect ? 'button' : undefined}
            tabIndex={onSelect ? 0 : undefined}
            onClick={
                onSelect
                    ? (e) => {
                          if (e.target.closest('button, input, textarea, a, .seg-val--editable')) return;
                          onSelect(character);
                      }
                    : undefined
            }
            onKeyDown={
                onSelect
                    ? (e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              onSelect(character);
                          }
                      }
                    : undefined
            }
            aria-pressed={onSelect ? isSelected : undefined}
            title={onSelect ? `View ${character.name}` : undefined}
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
                    {showLocationLine ? (
                        <div className="cc-location" title={currentLocation}>
                            {currentLocation}
                        </div>
                    ) : null}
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

            {showStatusEffects && (seEntries.length > 0 || !isCompact) && (
                <div className={`cc-section ${isCompact ? 'cc-section--compact' : ''}`}>
                    {!isCompact && <span className="cc-section-label">Status</span>}
                    {seEntries.length > 0 ? (
                        <div className={`cc-status-list ${isCompact ? 'cc-status-list--compact' : ''}`}>
                            {seEntries.map(([effect, turns]) => (
                                <span key={effect} className="cc-status-badge">
                                    {effect}{' '}
                                    <em>
                                        {turns}
                                        {isCompact ? ' tr' : ' turns'}
                                    </em>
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
