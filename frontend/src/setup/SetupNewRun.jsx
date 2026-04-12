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
                <p className="setup-sub setup-sub--muted">Cloud inference by default · expand Advanced if you use Ollama</p>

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
                            <select value={userChar} onChange={handleUserChange} disabled={!roster.length}>
                                {!roster.length ? (
                                    <option value="">No characters — pick another world or add one</option>
                                ) : null}
                                {roster.map((c) => (
                                    <option key={c} value={c.toLowerCase()}>
                                        {c}
                                    </option>
                                ))}
                            </select>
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
                                placeholder="Optional"
                                autoComplete="off"
                            />
                        </div>
                        <div className="sf">
                            <label>Session name (optional)</label>
                            <input
                                value={sessionLabel}
                                onChange={(e) => setSessionLabel(e.target.value)}
                                placeholder="Auto if empty"
                                autoComplete="off"
                            />
                        </div>
                    </div>

                    <details className="setup-advanced">
                        <summary>Advanced</summary>
                        <div className="sf-grid" style={{ marginTop: '0.75rem' }}>
                            <div className="sf">
                                <label>Inference</label>
                                <select value={playMode} onChange={(e) => setPlayMode(e.target.value)}>
                                    <option value="api">Cloud (Groq)</option>
                                    <option value="local">This PC (Ollama)</option>
                                </select>
                            </div>
                            <div className="sf">
                                <label>Font</label>
                                <select value={fontMode} onChange={(e) => setFontMode(e.target.value)}>
                                    <option value="jjk">Themed</option>
                                    <option value="neutral">Neutral</option>
                                </select>
                            </div>
                            <div className="sf" style={{ gridColumn: '1 / -1' }}>
                                <label>Token budget (free APIs)</label>
                                <select
                                    value={tokenEconomyPreset}
                                    onChange={(e) => setTokenEconomyPreset(e.target.value)}
                                >
                                    <option value="off">Off — full prompts</option>
                                    <option value="moderate">Moderate — smaller context</option>
                                    <option value="aggressive">Aggressive — minimal (skips referee LLM)</option>
                                </select>
                                <p className="setup-sub setup-sub--muted" style={{ marginTop: '0.35rem' }}>
                                    Moderate trims history, RAG, dialogue examples, and caps output length.
                                    Aggressive also skips the pre-turn validation API call — use when you trust
                                    your own inputs.
                                </p>
                            </div>
                            <div className="sf">
                                <label>RP style</label>
                                <select value={rpStyle} onChange={(e) => setRpStyle(e.target.value)}>
                                    <option value="balanced">Balanced</option>
                                    <option value="romance">Romance / character-first</option>
                                    <option value="slice">Slice of life</option>
                                    <option value="tactical">Tactical / systems-heavy</option>
                                </select>
                            </div>
                            <div className="sf">
                                <label>Inventory system</label>
                                <select
                                    value={useInventory ? 'on' : 'off'}
                                    onChange={(e) => setUseInventory(e.target.value === 'on')}
                                >
                                    <option value="on">Enabled</option>
                                    <option value="off">Disabled</option>
                                </select>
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
                            <button
                                type="button"
                                className="setup-init-error__dismiss"
                                aria-label="Dismiss"
                                onClick={onDismissInitError}
                            >
                                ×
                            </button>
                        </div>
                    ) : null}
                </form>
            </div>
        </div>
    );
}
