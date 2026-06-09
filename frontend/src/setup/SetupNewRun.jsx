import { useEffect, useState } from 'react';
import CustomSelect from '../components/ui/CustomSelect';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';

export default function SetupNewRun({
    apiBase,
    onBack,
    onStart,
    loading,
    isDemoMode,
    worldName,
    setWorldName,
    roster,
    userChar,
    handleUserChange,
    npcList,
    toggleNpc,
    sessionLabel,
    setSessionLabel,
    startChapter,
    setStartChapter,
    setupScene,
    setSetupScene,
    playMode,
    setPlayMode,
    fontMode,
    setFontMode,
    tokenEconomyPreset,
    setTokenEconomyPreset,
    useInventory,
    setUseInventory,
    sessionSystems,
    setSessionSystems,
    initError = '',
    onDismissInitError = () => {},
    rosterFetchFailed = false,
}) {
    const [catalogWorlds, setCatalogWorlds] = useState([]);
    const [loadingCatalog, setLoadingCatalog] = useState(true);

    useEffect(() => {
        if (!apiBase) {
            setLoadingCatalog(false);
            return;
        }
        let isMounted = true;
        fetch(`${apiBase}/api/home/catalog`, { signal: AbortSignal.timeout(10000) })
            .then((r) => {
                if (!r.ok) throw new Error();
                return r.json();
            })
            .then((d) => {
                if (isMounted && Array.isArray(d.worlds)) {
                    setCatalogWorlds(d.worlds);
                }
            })
            .catch(() => {})
            .finally(() => {
                if (isMounted) setLoadingCatalog(false);
            });
        return () => {
            isMounted = false;
        };
    }, [apiBase]);

    // Format options for CustomSelect. Ensure the current worldName is an option even if catalog fails/misses it.
    const worldOptions = catalogWorlds.map(w => ({
        label: w.display_name || w.id,
        value: w.id
    }));
    
    // If the current world isn't in the catalog, add it manually
    if (worldName && !worldOptions.some(o => o.value === worldName.toLowerCase())) {
        worldOptions.push({ label: worldName, value: worldName.toLowerCase() });
    }

    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--screen">
                <GhostButton type="button" className="setup-back et-btn--link" onClick={onBack}>
                    ← Back
                </GhostButton>
                <h1 className="setup-screen-title">New run</h1>

                {isDemoMode && (
                    <div className="setup-demo-banner">
                        Backend offline. Demo roster only.
                    </div>
                )}

                {rosterFetchFailed && !isDemoMode && worldName.trim() ? (
                    <div className="setup-demo-banner">
                        Couldn&apos;t load the roster for this world. Check the world id and that the API is running.
                    </div>
                ) : null}

                <form onSubmit={onStart}>
                    <div className="sf-grid">
                        <div className="sf">
                            <label>World</label>
                            <CustomSelect
                                value={worldName}
                                onChange={(v) => setWorldName(v.toLowerCase())}
                                disabled={loadingCatalog}
                                placeholder={loadingCatalog ? "Loading worlds..." : "Select world..."}
                                options={worldOptions}
                            />
                        </div>
                        <div className="sf">
                            <label>You play as</label>
                            <CustomSelect
                                value={userChar}
                                onChange={handleUserChange}
                                disabled={!roster.length}
                                placeholder={!roster.length ? 'No characters. Pick another world.' : 'Select character...'}
                                options={(roster || []).map(c => ({ label: c, value: c.toLowerCase() }))}
                            />
                        </div>
                        <div className="sf" style={{ gridColumn: '1 / -1' }}>
                            <label>Scene</label>
                            <input
                                value={setupScene}
                                onChange={(e) => setSetupScene(e.target.value)}
                                autoComplete="off"
                            />
                        </div>
                        <div className="sf">
                            <label>Chapter label (optional)</label>
                            <input
                                value={startChapter}
                                onChange={(e) => setStartChapter(e.target.value)}
                                autoComplete="off"
                            />
                        </div>
                        <div className="sf">
                            <label>Session name (optional)</label>
                            <input
                                value={sessionLabel}
                                onChange={(e) => setSessionLabel(e.target.value)}
                                autoComplete="off"
                            />
                        </div>
                    </div>

                    <details className="setup-advanced">
                        <summary>Advanced</summary>
                        <div className="sf-grid" style={{ marginTop: '0.75rem' }}>
                            <div className="sf">
                                <label>Inference</label>
                                <CustomSelect 
                                    value={playMode} 
                                    onChange={setPlayMode} 
                                    options={[
                                        { label: 'Cloud (Groq)', value: 'api' },
                                        { label: 'This PC (Ollama)', value: 'local' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Font</label>
                                <CustomSelect 
                                    value={fontMode} 
                                    onChange={setFontMode} 
                                    options={[
                                        { label: 'Themed', value: 'jjk' },
                                        { label: 'Neutral', value: 'neutral' },
                                    ]}
                                />
                            </div>
                            <div className="sf" style={{ gridColumn: '1 / -1' }}>
                                <label>Token budget (free APIs)</label>
                                <CustomSelect
                                    value={tokenEconomyPreset}
                                    onChange={setTokenEconomyPreset}
                                    upwards
                                    options={[
                                        { label: 'Off (full prompts)', value: 'off' },
                                        { label: 'Moderate', value: 'moderate' },
                                        { label: 'Aggressive', value: 'aggressive' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Inventory system</label>
                                <CustomSelect
                                    value={useInventory ? 'on' : 'off'}
                                    onChange={(v) => {
                                        const on = v === 'on';
                                        setUseInventory(on);
                                        setSessionSystems?.((s) => ({ ...(s || {}), inventory: on }));
                                    }}
                                    upwards
                                    options={[
                                        { label: 'Enabled', value: 'on' },
                                        { label: 'Disabled', value: 'off' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Techniques / combat mechanics</label>
                                <CustomSelect
                                    value={sessionSystems?.techniques ? 'on' : 'off'}
                                    onChange={(v) => setSessionSystems?.((s) => ({ ...(s || {}), techniques: v === 'on' }))}
                                    upwards
                                    options={[
                                        { label: 'Enabled', value: 'on' },
                                        { label: 'Disabled', value: 'off' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>NPC tactical decision stage</label>
                                <CustomSelect
                                    value={sessionSystems?.npc_intent ? 'on' : 'off'}
                                    onChange={(v) => setSessionSystems?.((s) => ({ ...(s || {}), npc_intent: v === 'on' }))}
                                    upwards
                                    options={[
                                        { label: 'Enabled', value: 'on' },
                                        { label: 'Disabled', value: 'off' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Rule validation stage</label>
                                <CustomSelect
                                    value={sessionSystems?.rules_validation ? 'on' : 'off'}
                                    onChange={(v) => setSessionSystems?.((s) => ({ ...(s || {}), rules_validation: v === 'on' }))}
                                    upwards
                                    options={[
                                        { label: 'Enabled', value: 'on' },
                                        { label: 'Disabled', value: 'off' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Analyst state extraction</label>
                                <CustomSelect
                                    value={sessionSystems?.analyst ? 'on' : 'off'}
                                    onChange={(v) => setSessionSystems?.((s) => ({ ...(s || {}), analyst: v === 'on' }))}
                                    upwards
                                    options={[
                                        { label: 'Enabled', value: 'on' },
                                        { label: 'Disabled', value: 'off' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Memory retrieval/updates</label>
                                <CustomSelect
                                    value={sessionSystems?.memory ? 'on' : 'off'}
                                    onChange={(v) => setSessionSystems?.((s) => ({ ...(s || {}), memory: v === 'on' }))}
                                    upwards
                                    options={[
                                        { label: 'Enabled', value: 'on' },
                                        { label: 'Disabled', value: 'off' },
                                    ]}
                                />
                            </div>
                        </div>
                    </details>

                    <div className="sf" style={{ marginTop: '1.5rem' }}>
                        <label>In scene</label>
                        <div className="char-grid">
                            {roster.map((c) => {
                                const low = c.toLowerCase();
                                if (low === userChar) return null;
                                const isActive = npcList.includes(low);
                                return (
                                    <button
                                        key={c}
                                        type="button"
                                        className={`char-tag ${isActive ? 'active' : ''}`}
                                        onClick={() => toggleNpc(c)}
                                    >
                                        {c}
                                    </button>
                                );
                            })}
                        </div>
                    </div>

                    <PrimaryButton className="setup-btn" type="submit" disabled={loading}>
                        {loading ? 'Starting…' : 'Enter'}
                    </PrimaryButton>
                    {initError ? (
                        <div className="setup-init-error" role="alert">
                            {initError}
                        <GhostButton type="button" className="setup-init-error__dismiss et-btn--icon et-btn--ghost" onClick={onDismissInitError} aria-label="Dismiss">
                            ×
                        </GhostButton>
                        </div>
                    ) : null}
                </form>
            </div>
        </div>
    );
}
