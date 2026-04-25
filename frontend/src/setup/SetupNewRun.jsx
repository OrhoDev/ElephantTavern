import CustomSelect from '../components/ui/CustomSelect';

export default function SetupNewRun({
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
    rpStyle,
    setRpStyle,
    useInventory,
    setUseInventory,
    initError = '',
    onDismissInitError = () => {},
    rosterFetchFailed = false,
}) {
    return (
        <div className="setup-wrap">
            <div className="setup-card setup-card--screen">
                <button type="button" className="setup-back" onClick={onBack}>
                    ← Back
                </button>
                <h1 className="setup-screen-title">New run</h1>

                {isDemoMode && (
                    <div className="setup-demo-banner">
                        Backend unreachable — demo roster only.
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
                            <input
                                value={worldName}
                                onChange={(e) => setWorldName(e.target.value.toLowerCase())}
                                autoComplete="off"
                            />
                        </div>
                        <div className="sf">
                            <label>You play as</label>
                            <CustomSelect
                                value={userChar}
                                onChange={handleUserChange}
                                disabled={!roster.length}
                                placeholder={!roster.length ? "No characters — pick another world or add one" : "Select character..."}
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
                                        { label: 'Off — full prompts', value: 'off' },
                                        { label: 'Moderate — smaller context', value: 'moderate' },
                                        { label: 'Aggressive — minimal (skips referee LLM)', value: 'aggressive' },
                                    ]}
                                />
                                <p className="setup-sub setup-sub--muted" style={{ marginTop: '0.35rem' }}>
                                    Moderate trims history, RAG, dialogue examples, and caps output length.
                                    Aggressive also skips the pre-turn validation API call.
                                </p>
                            </div>
                            <div className="sf">
                                <label>RP style</label>
                                <CustomSelect 
                                    value={rpStyle} 
                                    onChange={setRpStyle} 
                                    upwards
                                    options={[
                                        { label: 'Balanced', value: 'balanced' },
                                        { label: 'Romance / character-first', value: 'romance' },
                                        { label: 'Slice of life', value: 'slice' },
                                        { label: 'Tactical / systems-heavy', value: 'tactical' },
                                    ]}
                                />
                            </div>
                            <div className="sf">
                                <label>Inventory system</label>
                                <CustomSelect
                                    value={useInventory ? 'on' : 'off'}
                                    onChange={(v) => setUseInventory(v === 'on')}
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

                    <button className="setup-btn" type="submit" disabled={loading}>
                        {loading ? 'Starting…' : 'Enter'}
                    </button>
                    {initError ? (
                        <div className="setup-init-error" role="alert">
                            {initError}
                        <button type="button" className="setup-init-error__dismiss" onClick={onDismissInitError}>
                            ×
                        </button>
                        </div>
                    ) : null}
                </form>
            </div>
        </div>
    );
}
