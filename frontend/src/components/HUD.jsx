import { useSpring, animated } from '@react-spring/web';
import { SPRING_SNAPPY } from '../../springs';
import CharacterCard from './hud/CharacterCard';
import TurnTracker from './hud/TurnTracker';
import CustomSelect from './ui/CustomSelect';
import GhostButton from './ui/GhostButton';

function playTrackSelectOptions(tracks) {
    return (tracks || [])
        .map((t) => {
            if (typeof t === 'string') {
                const s = t.trim();
                return s ? { label: s, value: s } : null;
            }
            const f = String(t?.file ?? '').trim();
            if (!f) return null;
            const lbl = String(t?.name ?? f).trim() || f;
            return { label: lbl, value: f };
        })
        .filter(Boolean);
}

const MOODS = [
    { id: 'dusk', label: 'Dusk' },
    { id: 'paper', label: 'Paper' },
    { id: 'noir', label: 'Noir' },
];

export default function HUD({
    isOpen,
    characters,
    scene,
    isMuted,
    setIsMuted,
    tracks,
    currentTrack,
    setCurrentTrack,
    isDemoMode,
    fontMode,
    setFontMode,
    viewMode,
    setViewMode,
    worldConfig,
    turnCount,
    onPatchCharacter,
    userCharacterName,
    directStatEdit,
    visualMood,
    setVisualMood,
}) {
    const uiCfg = worldConfig?.ui_config || {};
    const resourceConfig = uiCfg.resources || [];
    const showCooldowns = uiCfg.show_cooldowns !== false;
    const showStatusEffects = uiCfg.show_status_effects !== false;
    const showTurnCounter = uiCfg.show_turn_counter !== false;

    const drawerSpring = useSpring({
        transform: isOpen ? 'translateX(0%)' : 'translateX(-100%)',
        opacity: isOpen ? 1 : 0.4,
        config: SPRING_SNAPPY,
    });

    const fallbackResources =
        resourceConfig.length > 0
            ? resourceConfig
            : (() => {
                  const math = worldConfig?.system_math || {};
                  const res = [];
                  if (math.health_stat) res.push({ key: 'hp', display: math.health_stat, color: '#ff4444', max_key: 'max_hp' });
                  if (math.energy_stat) res.push({ key: 'energy', display: math.energy_stat, color: '#8844ff', max_key: 'max_energy' });
                  return res;
              })();

    const toggleView = () => {
        setViewMode(viewMode === 'panels' ? 'reader' : 'panels');
    };

    return (
        <div className={`hud hud--play ${!isOpen ? 'closed' : ''}`}>
            <animated.div className="hud-inner glass-panel" style={drawerSpring}>
                <div className="hud-title">
                    <span className="hud-brand">ElephantTavern</span>
                </div>
                <div className="hud-scene-line">
                    <span className="hud-scene-label">Scene</span>
                    <span className="hud-scene-name">{scene || '—'}</span>
                    {isDemoMode && <span className="hud-demo-pill">demo</span>}
                </div>

                {showTurnCounter && <TurnTracker turnCount={turnCount} />}

                <div className="hud-chars">
                    {characters.length === 0 && (
                        <p className="hud-no-chars">No characters in view yet.</p>
                    )}
                    {characters.map((c, i) => (
                        <CharacterCard
                            key={`${c.name}-${i}`}
                            character={c}
                            resourceConfig={fallbackResources}
                            showCooldowns={showCooldowns}
                            showStatusEffects={showStatusEffects}
                            index={i}
                            onPatch={directStatEdit ? onPatchCharacter : undefined}
                            godMode={!!directStatEdit && !!onPatchCharacter}
                            userCharacterName={userCharacterName}
                        />
                    ))}
                </div>

                <div className="hud-look">
                    <div className="hud-look-label">Mood</div>
                    <div className="hud-mood-row">
                        {MOODS.map((m) => (
                            <GhostButton
                                key={m.id}
                                type="button"
                                className={`hud-mood-btn et-btn--sm ${visualMood === m.id ? 'active' : ''}`}
                                onClick={() => setVisualMood(m.id)}
                            >
                                {m.label}
                            </GhostButton>
                        ))}
                    </div>
                    <div className="hud-look-row">
                        <GhostButton type="button" className="hud-look-btn et-btn--sm" onClick={toggleView}>
                            {viewMode === 'panels' ? 'Storybook layout' : 'Reader layout'}
                        </GhostButton>
                        <GhostButton
                            type="button"
                            className="hud-look-btn et-btn--sm"
                            onClick={() => setFontMode(fontMode === 'jjk' ? 'neutral' : 'jjk')}
                            title="Typography"
                        >
                            {fontMode === 'jjk' ? 'Themed type' : 'Clean type'}
                        </GhostButton>
                    </div>
                </div>

                <div className="hud-audio">
                    <div className="hud-audio-label">Sound</div>
                    <div className="hud-audio-row">
                        <GhostButton type="button" className="hud-icon-btn et-btn--icon" onClick={() => setIsMuted(!isMuted)}>
                            {isMuted ? 'Unmute' : 'Mute'}
                        </GhostButton>
                    </div>
                    {playTrackSelectOptions(tracks).length > 0 ? (
                        <CustomSelect
                            value={currentTrack}
                            onChange={setCurrentTrack}
                            upwards
                            options={playTrackSelectOptions(tracks)}
                        />
                    ) : (
                        <p className="hud-muted">No tracks yet. Add audio in Studio → Library.</p>
                    )}
                </div>

            </animated.div>
        </div>
    );
}
