import { useCallback, useState } from 'react';
import GhostButton from './ui/GhostButton';
import PrimaryButton from './ui/PrimaryButton';

export default function BackendSetupModal({ apiBase, onContinue }) {
    const [groqKey, setGroqKey] = useState('');
    const [ollamaAck, setOllamaAck] = useState(false);
    const [checkMessage, setCheckMessage] = useState('');
    const [checkOk, setCheckOk] = useState(false);
    const [busy, setBusy] = useState(false);

    const fetchHealth = useCallback(async () => {
        const res = await fetch(`${apiBase}/api/health`, { signal: AbortSignal.timeout(5000) });
        if (!res.ok) throw new Error(`Health check failed (${res.status})`);
        return res.json();
    }, [apiBase]);

    const saveGroqKey = async () => {
        const s = groqKey.trim();
        if (!s) return;
        const res = await fetch(`${apiBase}/api/keys/GROQ_API_KEY`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ value: s }),
        });
        if (!res.ok) {
            const d = await res.json().catch(() => ({}));
            throw new Error(d.detail || 'Could not save API key');
        }
    };

    const ensureOllamaUrl = async () => {
        const res = await fetch(`${apiBase}/api/keys/OLLAMA_BASE_URL`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ value: 'http://localhost:11434' }),
        });
        if (!res.ok) {
            const d = await res.json().catch(() => ({}));
            throw new Error(d.detail || 'Could not save Ollama URL');
        }
    };

    const runCheck = async () => {
        setBusy(true);
        setCheckMessage('');
        setCheckOk(false);
        try {
            if (groqKey.trim()) {
                await saveGroqKey();
            } else if (ollamaAck) {
                await ensureOllamaUrl();
            }
            const h = await fetchHealth();
            const ok = Boolean(h.has_any_backend);
            setCheckOk(ok);
            if (ok) {
                setCheckMessage('Connected. You are ready to play.');
            } else if (ollamaAck) {
                setCheckMessage(
                    (h.message || 'No model detected.') +
                        ' Make sure Ollama is running at http://localhost:11434.',
                );
            } else {
                setCheckMessage(h.message || 'Paste a Groq key above, or enable Ollama below.');
            }
            return ok;
        } catch (e) {
            setCheckMessage(e?.message || "Couldn't reach the ElephantTavern API. Is the server running (npm start)?");
            setCheckOk(false);
            return false;
        } finally {
            setBusy(false);
        }
    };

    const handleContinue = async () => {
        const ok = checkOk || (await runCheck());
        if (!ok) return;
        try {
            await onContinue();
        } catch (e) {
            setCheckMessage(e?.message || 'Could not continue.');
        }
    };

    return (
        <div className="et-backend-gate" role="dialog" aria-modal="true" aria-labelledby="et-backend-gate-title">
            <div className="et-backend-gate__panel setup-card">
                <h1 id="et-backend-gate-title" className="setup-screen-title et-backend-gate__title">
                    Connect a model
                </h1>
                <p className="setup-sub setup-sub--muted et-backend-gate__lead">
                    Groq key or local Ollama. Keys stay on this machine.
                </p>

                <section className="et-backend-gate__primary" aria-labelledby="et-backend-gate-groq">
                    <div className="et-backend-gate__primary-head">
                        <h2 id="et-backend-gate-groq" className="et-backend-gate__card-title">
                            Groq
                        </h2>
                        <span className="et-backend-gate__badge">Free tier</span>
                    </div>
                    <a
                        className="et-backend-gate__link-btn"
                        href="https://console.groq.com"
                        target="_blank"
                        rel="noreferrer"
                    >
                        Get a free key
                    </a>
                    <label className="et-backend-gate__label et-sr-only" htmlFor="et-groq-key">
                        Groq API key
                    </label>
                    <input
                        id="et-groq-key"
                        type="password"
                        autoComplete="off"
                        className="et-backend-gate__input"
                        value={groqKey}
                        onChange={(e) => {
                            setGroqKey(e.target.value);
                            setCheckOk(false);
                            setCheckMessage('');
                        }}
                        placeholder="gsk_…"
                    />
                </section>

                <details className="et-backend-gate__alt">
                    <summary>Or use Ollama on this PC</summary>
                    <p className="et-backend-gate__alt-note">
                        Ollama must be running on port 11434.
                    </p>
                    <label className="et-backend-gate__check">
                        <input
                            type="checkbox"
                            checked={ollamaAck}
                            onChange={(e) => {
                                setOllamaAck(e.target.checked);
                                setCheckOk(false);
                                setCheckMessage('');
                            }}
                        />
                        <span>Ollama is running on localhost:11434</span>
                    </label>
                </details>

                {checkMessage ? (
                    <p
                        className={`et-backend-gate__result ${checkOk ? 'et-backend-gate__result--ok' : 'et-backend-gate__result--bad'}`}
                        role="status"
                    >
                        {checkMessage}
                    </p>
                ) : null}

                <div className="et-backend-gate__actions">
                    <PrimaryButton type="button" className="setup-btn" disabled={busy} onClick={() => void handleContinue()}>
                        {busy ? 'Checking…' : checkOk ? 'Continue' : 'Save & continue'}
                    </PrimaryButton>
                    {!checkOk ? (
                        <GhostButton type="button" className="et-btn--link" disabled={busy} onClick={() => void runCheck()}>
                            Test connection only
                        </GhostButton>
                    ) : null}
                </div>
            </div>
        </div>
    );
}
