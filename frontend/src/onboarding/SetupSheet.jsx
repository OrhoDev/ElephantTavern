import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import CustomSelect from '../components/ui/CustomSelect';
import SimpleModelPickers from '../components/SimpleModelPickers';
import { markTourDone } from './tourSteps';
import { isValidPlayerLabel, saveTalkPrefs } from '../utils/talkPrefs';
import './setupSheet.css';

const OTHER_KEYS = [
    { key: 'GROQ_API_KEY', provider: 'groq', label: 'Groq' },
    { key: 'OPENAI_API_KEY', provider: 'openai', label: 'OpenAI' },
    { key: 'ANTHROPIC_API_KEY', provider: 'anthropic', label: 'Anthropic' },
    { key: 'GEMINI_API_KEY', provider: 'gemini', label: 'Google AI Studio' },
    { key: 'CEREBRAS_API_KEY', provider: 'cerebras', label: 'Cerebras' },
    { key: 'SAMBANOVA_API_KEY', provider: 'sambanova', label: 'SambaNova' },
    { key: 'MISTRAL_API_KEY', provider: 'mistral', label: 'Mistral' },
    { key: 'GITHUB_MODELS_TOKEN', provider: 'github_models', label: 'GitHub Models' },
    { key: 'COHERE_API_KEY', provider: 'cohere', label: 'Cohere' },
    { key: 'DEEPSEEK_API_KEY', provider: 'deepseek', label: 'DeepSeek' },
    { key: 'QWEN_API_KEY', provider: 'qwen', label: 'Qwen' },
];

async function postJson(url, body) {
    const r = await fetch(url, {
        method: 'POST',
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
        const detail = d.detail || d.error || `HTTP ${r.status}`;
        throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return d;
}

async function applyReady(apiBase, prefer) {
    await postJson(`${apiBase}/api/settings/models/apply-ready`, { prefer });
}

/**
 * Host-only first-run sheet: connect a backend, pick models, then clear next verbs.
 * Skip persists via et_product_tour_v6 so it does not return.
 */
export default function SetupSheet({
    apiBase,
    open,
    persistDone = true,
    onClose,
    onReady,
    onAction,
    talkCharacters = [],
}) {
    const base = (apiBase || '').replace(/\/$/, '');
    const [step, setStep] = useState('pick');
    const [keyValue, setKeyValue] = useState('');
    const [otherProvider, setOtherProvider] = useState('groq');
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState('');
    const [localInfo, setLocalInfo] = useState(null);
    const [smoke, setSmoke] = useState(null);
    const [smokeSlow, setSmokeSlow] = useState(false);
    const [customUrl, setCustomUrl] = useState('');
    const [runtime, setRuntime] = useState(null);
    const [playerName, setPlayerName] = useState('');

    const finish = useCallback((ready, action = null) => {
        if (persistDone) markTourDone();
        if (ready) onReady?.();
        onClose?.();
        if (action) onAction?.(action);
    }, [onAction, onClose, onReady, persistDone]);
    const finishRef = useRef(finish);
    finishRef.current = finish;

    const loadLocal = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/settings/local/discover`);
            if (!r.ok) return;
            const d = await r.json();
            setLocalInfo(d);
            setRuntime(d.runtime || null);
        } catch {
            setLocalInfo({ servers: [], tiers: [], recommended: null });
        }
    }, [base]);

    useEffect(() => {
        if (!open) return undefined;
        // Reset only when the sheet opens. Parent callbacks change after a
        // successful Save + Test (health refresh), and tying this to them
        // throws the user back to the first step.
        setStep('pick');
        setKeyValue('');
        setErr('');
        setBusy(false);
        setSmoke(null);
        setSmokeSlow(false);
        setPlayerName('');
        return undefined;
    }, [open]);

    useEffect(() => {
        if (!open) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape') finishRef.current(false);
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [open]);

    if (!open) return null;

    const saveAndTest = async (keyName, provider) => {
        const value = keyValue.trim();
        if (!value) {
            setErr('Paste a key first.');
            return;
        }
        setBusy(true);
        setErr('');
        try {
            await postJson(`${base}/api/keys/${keyName}`, { value });
            const test = await postJson(`${base}/api/keys/test/${provider}`);
            if (!test.ok) {
                throw new Error(test.error || 'That key did not work.');
            }
            await applyReady(base, provider);
            setStep('talk');
            onReady?.();
        } catch (e) {
            setErr(e.message || 'Could not save that key.');
        } finally {
            setBusy(false);
        }
    };

    const openLocal = () => {
        setErr('');
        setSmoke(null);
        setStep('local');
        void loadLocal();
    };

    const watchRuntime = async () => {
        const started = Date.now();
        for (;;) {
            const status = await fetch(`${base}/api/settings/local/runtime`).then((r) => r.json());
            setRuntime(status);
            if (status.state === 'done' || status.state === 'idle') return status;
            if (status.state === 'error' || status.state === 'cancelled') {
                throw new Error(status.error || 'Runtime download stopped.');
            }
            if (Date.now() - started > 1000 * 60 * 90) throw new Error('Runtime download is taking too long.');
            await new Promise((resolve) => setTimeout(resolve, 1000));
        }
    };

    const startOurs = async (beside) => {
        setBusy(true);
        setErr('');
        try {
            const started = await postJson(`${base}/api/settings/local/start`, { beside: Boolean(beside) });
            if (started.error) throw new Error(started.error);
            if (started.fetching) {
                setRuntime(started);
                await watchRuntime();
                const again = await postJson(`${base}/api/settings/local/start`, { beside: Boolean(beside) });
                if (again.error) throw new Error(again.error);
                if (again.vram_warning) setErr(again.vram_warning);
            } else if (started.vram_warning) {
                setErr(started.vram_warning);
            }
            await loadLocal();
        } catch (e) {
            setErr(e.message || 'Could not start a local runtime.');
        } finally {
            setBusy(false);
        }
    };

    const startKobold = async (variant) => {
        setBusy(true);
        setErr('');
        try {
            const started = await postJson(`${base}/api/settings/local/kobold`, { variant });
            if (started.error) throw new Error(started.error);
            if (started.fetching) {
                setRuntime(started);
                await watchRuntime();
                const again = await postJson(`${base}/api/settings/local/kobold`, { variant });
                if (again.error) throw new Error(again.error);
                if (again.reason) setErr(again.reason);
            } else if (started.reason) {
                setErr(started.reason);
            }
            await loadLocal();
        } catch (e) {
            setErr(e.message || 'Could not fetch KoboldCpp.');
        } finally {
            setBusy(false);
        }
    };

    const cancelRuntime = async () => {
        try {
            await postJson(`${base}/api/settings/local/runtime/cancel`, {});
        } catch {
            setErr('Could not cancel the download.');
        }
    };

    const pullTag = async (tag) => {
        setBusy(true);
        setErr('');
        try {
            await postJson(`${base}/api/settings/local/pull`, { tag });
            const started = Date.now();
            for (;;) {
                const status = await fetch(`${base}/api/settings/local/pull`).then((r) => r.json());
                if (status.state === 'done') break;
                if (status.state === 'error' || status.state === 'cancelled') {
                    throw new Error(status.error || 'Pull stopped.');
                }
                if (Date.now() - started > 1000 * 60 * 45) throw new Error('Pull is taking too long.');
                await new Promise((resolve) => setTimeout(resolve, 1500));
            }
            await loadLocal();
        } catch (e) {
            setErr(e.message || 'Could not download the model.');
        } finally {
            setBusy(false);
        }
    };

    const smokeModel = async (serverId, model) => {
        setBusy(true);
        setErr('');
        setSmoke(null);
        setSmokeSlow(false);
        const timer = window.setTimeout(() => setSmokeSlow(true), 15000);
        try {
            const result = await postJson(`${base}/api/settings/local/smoke`, {
                server_id: serverId,
                model,
            });
            setSmoke({ ...result, server_id: serverId, model });
        } catch (e) {
            setErr(e.message || 'Smoke test failed.');
        } finally {
            window.clearTimeout(timer);
            setSmokeSlow(false);
            setBusy(false);
        }
    };

    const acceptLocal = async (structured) => {
        if (!smoke?.server_id || !smoke?.model) return;
        setBusy(true);
        setErr('');
        try {
            await postJson(`${base}/api/settings/local/accept`, {
                server_id: smoke.server_id,
                model: smoke.model,
                structured,
                smoke,
            });
            setStep('talk');
            onReady?.();
        } catch (e) {
            setErr(e.message || 'Could not use that model.');
        } finally {
            setBusy(false);
        }
    };

    const saveCustomUrl = async () => {
        setBusy(true);
        setErr('');
        try {
            await postJson(`${base}/api/settings/local/url`, { base_url: customUrl.trim() });
            await loadLocal();
        } catch (e) {
            setErr(e.message || 'That address was not saved.');
        } finally {
            setBusy(false);
        }
    };

    const other = OTHER_KEYS.find((row) => row.provider === otherProvider) || OTHER_KEYS[0];
    const people = Array.isArray(talkCharacters) ? talkCharacters : [];

    const rememberName = () => {
        const name = playerName.trim();
        if (!isValidPlayerLabel(name)) return false;
        saveTalkPrefs({ playerName: name, personaId: '' });
        return true;
    };

    const leaveWithName = (action) => {
        if (action === 'import-card' && !rememberName()) {
            setErr(playerName.trim() ? 'Use a name other than You or Player.' : 'Enter your name first.');
            return;
        }
        rememberName();
        finish(true, action);
    };

    const startTalk = (persona) => {
        const name = playerName.trim();
        if (!isValidPlayerLabel(name)) {
            setErr(name ? 'Use a name other than You or Player.' : 'Enter your name first.');
            return;
        }
        saveTalkPrefs({ playerName: name, personaId: '' });
        finish(true, { kind: 'talk', persona });
    };

    return (
        <div className="et-setup-sheet" role="dialog" aria-modal="true" aria-labelledby="et-setup-title">
            <button type="button" className="et-setup-sheet__backdrop" aria-label="Close setup" onClick={() => finish(false)} />
            <div className="et-setup-sheet__panel glass specular-edge">
                {step === 'pick' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">Before you chat</h2>
                        <p className="et-setup-sheet__lead">
                            We&apos;ll connect a model for you. Pick one path — Save + Test does the rest.
                        </p>
                        <div className="et-setup-sheet__tiles">
                            <button type="button" className="et-setup-sheet__tile" onClick={() => { setErr(''); setStep('openrouter'); }}>
                                <span className="et-setup-sheet__tile-title">Use a key</span>
                                <span className="et-setup-sheet__tile-hint">OpenRouter, or another service you already have.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={openLocal}>
                                <span className="et-setup-sheet__tile-title">On this computer</span>
                                <span className="et-setup-sheet__tile-hint">Use a local server, or set one up if you have nothing.</span>
                            </button>
                        </div>
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" onClick={() => finish(false)}>Skip for now</GhostButton>
                        </div>
                    </>
                ) : null}

                {step === 'openrouter' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">OpenRouter</h2>
                        <p className="et-setup-sheet__lead">
                            <a className="et-setup-sheet__link" href="https://openrouter.ai/keys" target="_blank" rel="noreferrer">Get a key</a>
                            , paste it here, then Save + Test. We&apos;ll wire chat to use it.
                        </p>
                        <label className="et-setup-sheet__field">
                            <span>Key</span>
                            <input
                                className="et-setup-sheet__input"
                                type="password"
                                autoComplete="off"
                                value={keyValue}
                                onChange={(e) => setKeyValue(e.target.value)}
                                placeholder="Paste key…"
                            />
                        </label>
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('pick')}>Back</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('other')}>Another service</GhostButton>
                            <PrimaryButton type="button" disabled={busy} onClick={() => saveAndTest('OPENROUTER_API_KEY', 'openrouter')}>
                                {busy ? 'Testing…' : 'Save + Test'}
                            </PrimaryButton>
                        </div>
                    </>
                ) : null}

                {step === 'other' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">Your key</h2>
                        <p className="et-setup-sheet__lead">Pick the service, paste the key, then Save + Test.</p>
                        <label className="et-setup-sheet__field">
                            <span>Service</span>
                            <CustomSelect
                                value={otherProvider}
                                onChange={(v) => setOtherProvider(v)}
                                options={OTHER_KEYS.map((row) => ({ value: row.provider, label: row.label }))}
                            />
                        </label>
                        <label className="et-setup-sheet__field">
                            <span>Key</span>
                            <input
                                className="et-setup-sheet__input"
                                type="password"
                                autoComplete="off"
                                value={keyValue}
                                onChange={(e) => setKeyValue(e.target.value)}
                                placeholder="Paste key…"
                            />
                        </label>
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('pick')}>Back</GhostButton>
                            <PrimaryButton type="button" disabled={busy} onClick={() => saveAndTest(other.key, other.provider)}>
                                {busy ? 'Testing…' : 'Save + Test'}
                            </PrimaryButton>
                        </div>
                    </>
                ) : null}

                {step === 'local' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">On this computer</h2>
                        <p className="et-setup-sheet__lead">
                            {localInfo?.folder_note || 'Models already on a server are listed by server.'}
                        </p>
                        {(localInfo?.servers || []).map((server) => (
                            <div key={server.id}>
                                <p className="et-setup-sheet__note">{server.label}</p>
                                {(server.models || []).length ? (server.models || []).map((model) => (
                                    <button
                                        key={`${server.id}:${model}`}
                                        type="button"
                                        className="et-setup-sheet__tile"
                                        disabled={busy}
                                        onClick={() => smokeModel(server.id, model)}
                                    >
                                        <span className="et-setup-sheet__tile-title">{model}</span>
                                    </button>
                                )) : (
                                    <p className="et-setup-sheet__note">No model loaded.</p>
                                )}
                            </div>
                        ))}
                        {localInfo?.official_hint ? <p className="et-setup-sheet__note">{localInfo.official_hint}</p> : null}
                        {localInfo?.recommended ? (
                            <p className="et-setup-sheet__note">
                                This PC can run {localInfo.recommended.label} ({localInfo.recommended.tag}, about {localInfo.recommended.size_gb} GB).
                            </p>
                        ) : (
                            <p className="et-setup-sheet__note">No certified local tier fits this PC. A key is the reliable path.</p>
                        )}
                        {smokeSlow ? <p className="et-setup-sheet__note">On a slower computer this takes a few minutes. Leave this window open.</p> : null}
                        {smoke?.prose_ok ? (
                            <div className="et-setup-sheet__actions">
                                {smoke.schema_ok ? (
                                    <PrimaryButton type="button" disabled={busy} onClick={() => acceptLocal('same')}>Use for every job</PrimaryButton>
                                ) : null}
                                <GhostButton type="button" disabled={busy} onClick={() => acceptLocal('cloud')}>Key for structured jobs</GhostButton>
                                <GhostButton type="button" disabled={busy} onClick={() => acceptLocal('small')}>Small model for structured jobs</GhostButton>
                                <GhostButton type="button" disabled={busy} onClick={() => acceptLocal('degraded')}>Degraded structured jobs</GhostButton>
                            </div>
                        ) : null}
                        {runtime?.state === 'fetching' || runtime?.state === 'extracting' ? (
                            <p className="et-setup-sheet__note">
                                One-time runtime download. {runtime.bytes || 0} / {runtime.total || 0} bytes. The model is a second download.
                            </p>
                        ) : null}
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <label className="et-setup-sheet__field">
                            <span>Loopback URL</span>
                            <input
                                className="et-setup-sheet__input"
                                value={customUrl}
                                onChange={(e) => setCustomUrl(e.target.value)}
                                placeholder="http://127.0.0.1:1234"
                            />
                        </label>
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('pick')}>Back</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => loadLocal()}>Check again</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={saveCustomUrl}>Save URL</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => startOurs(false)}>Set this up</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => startOurs(true)}>Run our Ollama beside it</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => startKobold('nocuda')}>Get KoboldCpp</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => startKobold('cuda')}>CUDA build</GhostButton>
                            {runtime?.state === 'fetching' ? (
                                <GhostButton type="button" onClick={cancelRuntime}>Cancel download</GhostButton>
                            ) : null}
                            {localInfo?.recommended ? (
                                <PrimaryButton type="button" disabled={busy} onClick={() => pullTag(localInfo.recommended.tag)}>
                                    {busy ? 'Working…' : `Download ${localInfo.recommended.tag}`}
                                </PrimaryButton>
                            ) : null}
                        </div>
                    </>
                ) : null}

                {step === 'models' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">Which models?</h2>
                        <p className="et-setup-sheet__lead">
                            Story for the writing. Fast for everything else. Defaults are already set — change them only if you want.
                        </p>
                        <SimpleModelPickers apiBase={base} compact showFreeTier />
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" onClick={() => setStep('talk')}>Back</GhostButton>
                            <PrimaryButton type="button" onClick={() => setStep('talk')}>Use these</PrimaryButton>
                        </div>
                    </>
                ) : null}

                {step === 'talk' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">Talk</h2>
                        <p className="et-setup-sheet__lead">
                            Your name, then a person. That opens a one-character chat.
                        </p>
                        <label className="et-setup-sheet__field">
                            <span>Your name</span>
                            <input
                                className="et-setup-sheet__input"
                                type="text"
                                autoComplete="nickname"
                                autoFocus
                                value={playerName}
                                onChange={(e) => setPlayerName(e.target.value)}
                                placeholder="How should they address you?"
                            />
                        </label>
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        {people.length ? (
                            <div className="et-setup-sheet__tiles">
                                {people.map((persona) => (
                                    <button
                                        key={`${persona.world_id}:${persona.char_key}`}
                                        type="button"
                                        className="et-setup-sheet__tile"
                                        onClick={() => startTalk(persona)}
                                    >
                                        <span className="et-setup-sheet__tile-title">{persona.name}</span>
                                        {persona.world_label ? (
                                            <span className="et-setup-sheet__tile-hint">{persona.world_label}</span>
                                        ) : null}
                                    </button>
                                ))}
                            </div>
                        ) : (
                            <p className="et-setup-sheet__note">No one in the library yet.</p>
                        )}
                        <div className="et-setup-sheet__actions">
                            {people.length ? (
                                <GhostButton type="button" onClick={() => leaveWithName('import-card')}>Import a card</GhostButton>
                            ) : (
                                <PrimaryButton type="button" onClick={() => leaveWithName('import-card')}>Import a card</PrimaryButton>
                            )}
                            <GhostButton type="button" onClick={() => leaveWithName('import-st')}>Import a library</GhostButton>
                            <GhostButton type="button" onClick={() => setStep('models')}>Change models</GhostButton>
                        </div>
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" onClick={() => leaveWithName('demo-crossing')}>The Gate Gift</GhostButton>
                            <GhostButton type="button" onClick={() => leaveWithName('home')}>Home</GhostButton>
                        </div>
                    </>
                ) : null}
            </div>
        </div>
    );
}
