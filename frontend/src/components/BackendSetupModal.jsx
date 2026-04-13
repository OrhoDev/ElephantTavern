import { useCallback, useState } from 'react';

export default function BackendSetupModal({ apiBase, onContinue }) {
    const [groqKey, setGroqKey] = useState('');
    const [ollamaAck, setOllamaAck] = useState(false);
    const [checkMessage, setCheckMessage] = useState('');
    const [checkOk, setCheckOk] = useState(false);
    const [checking, setChecking] = useState(false);

    const fetchHealth = useCallback(async () => {
        const res = await fetch(`${apiBase}/api/health`, { signal: AbortSignal.timeout(5000) });
        if (!res.ok) throw new Error(`Health check failed (${res.status})`);
        return res.json();
    }, [apiBase]);

    const saveGroqKey = async () => {
        const s = groqKey.trim();
        await fetch(`${apiBase}/api/session_ui_prefs`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ groq_api_key: s || null }),
        });
    };

    const handleCheckConnection = async () => {
        setChecking(true);
        setCheckMessage('');
        setCheckOk(false);
        try {
            if (groqKey.trim()) {
                await saveGroqKey();
            }
            const h = await fetchHealth();
            setCheckMessage(h.message || '');
            setCheckOk(Boolean(h.has_any_backend));
            if (!h.has_any_backend && ollamaAck) {
                setCheckMessage(
                    (h.message || '') +
                        ' If Ollama is running, ensure it responds at http://127.0.0.1:11434/api/tags',
                );
            }
        } catch (_e) {
            setCheckMessage("Couldn't reach the ElephantTavern API. Is the server running (npm start)?");
            setCheckOk(false);
        } finally {
            setChecking(false);
        }
    };

    const canContinue = checkOk;

    return (
        <div className="et-backend-gate" role="dialog" aria-modal="true" aria-labelledby="et-backend-gate-title">
            <div className="et-backend-gate__panel setup-card">
                <h1 id="et-backend-gate-title" className="setup-screen-title">
                    Before you begin
                </h1>
                <p className="setup-sub setup-sub--muted">
                    ElephantTavern needs an AI backend to generate responses. You can use a free Groq API key or a
                    local Ollama model.
                </p>

                <div className="et-backend-gate__cards">
                    <div className="et-backend-gate__card">
                        <h2 className="et-backend-gate__card-title">Groq (free, recommended)</h2>
                        <p className="setup-sub" style={{ marginBottom: '0.75rem' }}>
                            Get a key at{' '}
                            <a href="https://console.groq.com" target="_blank" rel="noreferrer">
                                console.groq.com
                            </a>
                            . Keys stay on this machine (sent to your local API only).
                        </p>
                        <label className="et-backend-gate__label" htmlFor="et-groq-key">
                            API key
                        </label>
                        <input
                            id="et-groq-key"
                            type="password"
                            autoComplete="off"
                            className="et-backend-gate__input"
                            value={groqKey}
                            onChange={(e) => setGroqKey(e.target.value)}
                            placeholder="gsk_…"
                        />
                    </div>

                    <div className="et-backend-gate__card">
                        <h2 className="et-backend-gate__card-title">Ollama (local, private)</h2>
                        <p className="setup-sub" style={{ marginBottom: '0.75rem' }}>
                            Run Ollama on this PC. The app checks{' '}
                            <code className="et-backend-gate__code">localhost:11434</code>.
                        </p>
                        <label className="et-backend-gate__check">
                            <input
                                type="checkbox"
                                checked={ollamaAck}
                                onChange={(e) => setOllamaAck(e.target.checked)}
                            />
                            <span>I have Ollama running on localhost:11434</span>
                        </label>
                    </div>
                </div>

                <div className="et-backend-gate__actions">
                    <button type="button" className="setup-btn" onClick={handleCheckConnection} disabled={checking}>
                        {checking ? 'Checking…' : 'Check connection'}
                    </button>
                    {checkMessage ? (
                        <p
                            className={`et-backend-gate__result ${checkOk ? 'et-backend-gate__result--ok' : 'et-backend-gate__result--bad'}`}
                        >
                            {checkMessage}
                        </p>
                    ) : null}
                    <button
                        type="button"
                        className="setup-btn et-backend-gate__continue"
                        disabled={!canContinue}
                        onClick={async () => {
                            if (groqKey.trim()) {
                                await saveGroqKey();
                            }
                            await onContinue();
                        }}
                    >
                        Continue
                    </button>
                </div>
            </div>
        </div>
    );
}
