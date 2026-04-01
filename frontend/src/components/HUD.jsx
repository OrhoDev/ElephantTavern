import CharacterCard from './hud/CharacterCard';
import TurnTracker from './hud/TurnTracker';

export default function HUD({ isOpen, characters, scene, isMuted, setIsMuted, tracks, currentTrack, setCurrentTrack, isDemoMode, smartBgm, setSmartBgm, fontMode, setFontMode, viewMode, setViewMode, apiStatus, worldConfig, turnCount, onHistoryToggle, sessionId, onExport, onNewSimulation, onSyncProgression }) {
    const uiCfg = worldConfig?.ui_config || {};
    const resourceConfig = uiCfg.resources || [];
    const showCooldowns = uiCfg.show_cooldowns !== false;
    const showStatusEffects = uiCfg.show_status_effects !== false;
    const showTurnCounter = uiCfg.show_turn_counter !== false;

    // Auto-detect fallback from system_math if no ui_config.resources
    const fallbackResources = resourceConfig.length > 0 ? resourceConfig : (() => {
        const math = worldConfig?.system_math || {};
        const res = [];
        if (math.health_stat) res.push({ key: 'hp', display: math.health_stat, color: '#ff4444', max_key: 'max_hp' });
        if (math.energy_stat) res.push({ key: 'energy', display: math.energy_stat, color: '#8844ff', max_key: 'max_energy' });
        return res;
    })();

    const viewModes = ['panels', 'regular', 'systems'];
    const cycleViewMode = () => {
        const idx = viewModes.indexOf(viewMode);
        const next = viewModes[(idx + 1) % viewModes.length];
        setViewMode(next);
    };

    return (
        <div className={`hud ${!isOpen ? 'closed' : ''}`}>
            <div className="hud-inner">
            <div className="hud-title">
                <span>ELEPHANTTAVERN</span>
                <span className="sep">memory-forward simulation</span>
            </div>
            <div className="hud-scene">{scene || 'NO SCENE'} {isDemoMode && <span style={{color: '#d44'}}>(DEMO)</span>}</div>

            {/* Turn Tracker */}
            {showTurnCounter && <TurnTracker turnCount={turnCount} />}

            {/* Character Cards */}
            <div className="hud-chars">
                {characters.length === 0 && <p style={{ color: '#151515', fontSize: '.52rem', letterSpacing: '.2em', textTransform: 'uppercase', textAlign: 'center', marginTop: '1rem' }}>NO COMBATANTS</p>}
                {characters.map((c, i) => (
                    <CharacterCard
                        key={i}
                        character={c}
                        resourceConfig={fallbackResources}
                        showCooldowns={showCooldowns}
                        showStatusEffects={showStatusEffects}
                        index={i}
                    />
                ))}
            </div>

            {/* API STATUS */}
            <div style={{ borderTop: '2px solid #111', padding: '.8rem' }}>
                {sessionId && (
                    <div style={{ color: '#333', fontSize: '.42rem', letterSpacing: '.15em', textTransform: 'uppercase', marginBottom: '.4rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        SESSION: {sessionId.substring(0, 25)}
                    </div>
                )}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '.3rem' }}>
                    <span style={{ color: '#444', fontSize: '.48rem', letterSpacing: '.25em', textTransform: 'uppercase' }}>API STATUS</span>
                    <div style={{ width: 6, height: 6, borderRadius: '50%', background: apiStatus?.groq === 'ACTIVE' ? '#0f0' : (apiStatus?.groq === 'OFFLINE' ? '#f00' : '#f80'), boxShadow: apiStatus?.groq === 'ACTIVE' ? '0 0 8px #0f0' : 'none' }} />
                </div>
                <div style={{ color: apiStatus?.groq === 'ACTIVE' ? '#666' : '#d44', fontSize: '.55rem', letterSpacing: '.15em', textTransform: 'uppercase', fontStyle: 'italic' }}>
                    {apiStatus?.groq === 'ACTIVE' ? 'STABLE' : (apiStatus?.groq === 'OFFLINE' ? 'OFFLINE' : `WAIT: ${apiStatus?.groq.replace('ERROR: Rate Limit. Resets in ', '')}`)}
                </div>
            </div>

            {/* Audio & UI Controls */}
            <div style={{ borderTop: '2px solid #111', padding: '.75rem 1rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '.6rem' }}>
                    <span style={{ color: '#8e8e8e', fontSize: '.66rem', letterSpacing: '.16em', textTransform: 'uppercase' }}>Audio & UI</span>
                </div>
                <div style={{ display: 'flex', gap: '6px', marginBottom: '.6rem', justifyContent: 'flex-start' }}>
                    <button 
                        onClick={() => setSmartBgm(!smartBgm)} 
                        className="btn-knt"
                        style={{ 
                            padding: '.34rem .62rem', fontSize: '.56rem', 
                            background: smartBgm ? '#d44' : 'transparent',
                            border: '2px solid #333',
                            borderLeft: '2px solid #333'
                        }}
                    >
                        {smartBgm ? 'SMART ON' : 'SMART OFF'}
                    </button>
                    <button 
                        onClick={() => setIsMuted(!isMuted)} 
                        className="btn-knt"
                        style={{ 
                            padding: '.34rem .62rem', fontSize: '.56rem',
                            border: '2px solid #333',
                            borderLeft: '2px solid #333'
                        }}
                    >
                        {isMuted ? 'UNMUTE' : 'MUTE'}
                    </button>
                    <button
                        onClick={() => setFontMode(fontMode === 'jjk' ? 'neutral' : 'jjk')}
                        className="btn-knt"
                        style={{
                            padding: '.34rem .62rem', fontSize: '.56rem',
                            border: '2px solid #333',
                            borderLeft: '2px solid #333'
                        }}
                    >
                        FONT: {fontMode === 'jjk' ? 'JJK' : 'NEUTRAL'}
                    </button>
                    <button
                        onClick={cycleViewMode}
                        className="btn-knt"
                        style={{
                            padding: '.34rem .62rem', fontSize: '.56rem',
                            border: '2px solid #333',
                            borderLeft: '2px solid #333'
                        }}
                    >
                        VIEW: {String(viewMode || 'panels').toUpperCase()}
                    </button>
                </div>
                {tracks.length > 0 ? (
                    <select value={currentTrack} onChange={e => setCurrentTrack(e.target.value)} style={{ width: '100%', background: '#080808', color: '#b6b6b6', border: '1px solid #222', fontSize: '.78rem', padding: '.48rem', outline: 'none' }}>
                        {tracks.map(t => <option key={t} value={t}>{t}</option>)}
                    </select>
                ) : (
                    <div style={{ color: '#777', fontSize: '.66rem', letterSpacing: '.08em' }}>NO AUDIO DATA</div>
                )}
            </div>

            </div>
        </div>
    );
}
