import { useRef, useEffect, useState, useMemo } from 'react';
import GhostButton from '../ui/GhostButton';
import TruncText from '../ui/TruncText';
import { normalizeInventoryList } from './inventoryUi';
import { normalizeStatusEffects } from '../../utils/statusUi';
import { resolvePortraitUrl } from '../../utils/portraitUrl';
import { isPlayerCharacter } from '../../utils/userDisplayName';
import {
    InventoryGrid,
    StatusEffectsGrid,
    SegmentedMeter,
    statsForDisplay,
} from './characterSheetUi';
import { shouldDimResourceMeter } from '../../utils/combatVitals';

import { API_BASE } from '../../utils/apiBase';
import AnalystPendingMark, { analystPendingSurfaceClass } from '../play/AnalystPendingMark';

function compactPreviewLine(character) {
    const raw = [character?.appearance, character?.personality]
        .map((s) => String(s || '').trim())
        .find(Boolean);
    if (!raw) return null;
    const one = raw.replace(/\s+/g, ' ');
    return one.length > 80 ? `${one.slice(0, 77)}…` : one;
}

function InventoryStrip({ items, maxVisible = 6, showEmpty = false }) {
    if (!items?.length && !showEmpty) return null;
    return (
        <div className="cc-inv-block">
            <span className="cc-inv-title">Items</span>
            {items?.length ? (
                <InventoryGrid items={items} maxVisible={maxVisible} emptyLabel="" />
            ) : (
                <p className="cc-inv-empty">None</p>
            )}
        </div>
    );
}

function StatusStrip({ items, maxVisible = 6, showEmpty = false }) {
    if (!items?.length && !showEmpty) return null;
    return (
        <div className="cc-inv-block cc-status-block">
            <span className="cc-inv-title">Status</span>
            {items?.length ? (
                <StatusEffectsGrid items={items} maxVisible={maxVisible} emptyLabel="" />
            ) : (
                <p className="cc-inv-empty">None</p>
            )}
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
    showEmptyStatus = false,
    showPreview = true,
    showLocation = true,
    sceneLocation = '',
    inventoryMaxVisible = 5,
    systemMath = null,
    onSelect = null,
    isSelected = false,
    /** When true (combat), every meter stays full opacity. */
    vitalsForceBright = false,
    /** Soft pulse when this cast member just spoke/acted. */
    isActiveSpeaker = false,
    statePending = false,
    locationPending = false,
}) {
    const stats = statsForDisplay(character, systemMath);
    const cooldowns = character.state?.cooldowns || {};
    const cdEntries = Object.entries(cooldowns);
    const statusList = useMemo(
        () => normalizeStatusEffects(character.state?.status_effects),
        [character.state?.status_effects],
    );

    const isCompact = compact;
    const isUser = isPlayerCharacter(character, {
        userToken: userCharacterName,
        personaId,
    });
    const previewLine = useMemo(() => compactPreviewLine(character), [character]);
    const invList = useMemo(() => normalizeInventoryList(character), [character]);
    const currentLocation = String(character?.current_location || '').trim();
    const currentLocationDisplay = String(
        character?.current_location_display || character?.current_location || '',
    ).trim();
    const sceneLoc = String(sceneLocation || '').trim();
    const locationDiffersFromScene = Boolean(
        currentLocation
        && sceneLoc
        && currentLocation.toLowerCase() !== sceneLoc.toLowerCase(),
    );
    const showLocationLine = Boolean(
        showLocation
        && !isCompact
        && currentLocation
        && (!sceneLoc || locationDiffersFromScene),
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

    const className = [
        'char-card',
        'asl',
        isUser ? 'char-card--player' : 'char-card--npc',
        damaged ? 'char-card-hit' : '',
        isCompact ? 'char-card--compact' : '',
        onSelect ? 'char-card--selectable' : '',
        isSelected ? 'char-card--selected' : '',
        isActiveSpeaker ? 'char-card--active-speaker' : '',
        (statePending || locationPending) ? 'char-card--state-pending' : '',
    ]
        .filter(Boolean)
        .join(' ');

    return (
        <div
            className={className}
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
            aria-busy={statePending || locationPending || undefined}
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
                        <AnalystPendingMark pending={locationPending} hideValueWhenPending>
                            <TruncText
                                as="span"
                                className="cc-location"
                                titleText={currentLocationDisplay || currentLocation}
                            >
                                {currentLocationDisplay || currentLocation}
                            </TruncText>
                        </AnalystPendingMark>
                    ) : null}
                    {character.relation_chip && !isCompact ? (
                        <div className="cc-chips">
                            {character.relation_chip ? (
                                <span className="cc-chip" title="Relation">{character.relation_chip}</span>
                            ) : null}
                        </div>
                    ) : null}
                    {showPreview && !isCompact && previewLine ? (
                        <TruncText as="div" className="cc-preview" titleText={previewLine}>
                            {previewLine}
                        </TruncText>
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
                                note={character?.state?.resource_captions?.[res.key] || ''}
                                dimmed={shouldDimResourceMeter({
                                    forceBright: vitalsForceBright,
                                    current,
                                    max,
                                })}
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

            {showInventory ? (
                <div className={analystPendingSurfaceClass(statePending)}>
                    <InventoryStrip
                        items={invList}
                        maxVisible={inventoryMaxVisible}
                        showEmpty={showEmptyInventory || isCompact}
                    />
                </div>
            ) : null}

            {showStatusEffects ? (
                <div className={analystPendingSurfaceClass(statePending)}>
                    <StatusStrip
                        items={statusList}
                        maxVisible={inventoryMaxVisible}
                        showEmpty={showEmptyStatus || isCompact}
                    />
                </div>
            ) : null}
        </div>
    );
}
