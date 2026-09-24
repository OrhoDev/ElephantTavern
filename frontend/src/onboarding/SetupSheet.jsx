import { useCallback, useEffect, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import CustomSelect from '../components/ui/CustomSelect';
import SimpleModelPickers from '../components/SimpleModelPickers';
import { markTourDone } from './tourSteps';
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
}) {
    const base = (apiBase || '').replace(/\/$/, '');
    const [step, setStep] = useState('pick');
    const [keyValue, setKeyValue] = useState('');
    const [otherProvider, setOtherProvider] = useState('groq');
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState('');
    const [ollama, setOllama] = useState(null);

    const finish = useCallback((ready, action = null) => {
        if (persistDone) markTourDone();
        if (ready) onReady?.();
        onClose?.();
        if (action) onAction?.(action);
    }, [onAction, onClose, onReady, persistDone]);

    const probeLocal = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/settings/local-backends`);
            if (!r.ok) return;
            const d = await r.json();
            setOllama(d.ollama || null);
        } catch {
            setOllama({ ok: false });
        }
    }, [base]);

    useEffect(() => {
        if (!open) return undefined;
        setStep('pick');
        setKeyValue('');
        setErr('');
        setBusy(false);
        void probeLocal();
        const onKey = (e) => {
            if (e.key === 'Escape') finish(false);
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [open, finish, probeLocal]);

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
            setStep('models');
            onReady?.();
        } catch (e) {
            setErr(e.message || 'Could not save that key.');
        } finally {
            setBusy(false);
        }
    };

    const useOllama = async () => {
        setBusy(true);
        setErr('');
        try {
            const test = await postJson(`${base}/api/keys/test/ollama`);
            if (!test.ok) {
                throw new Error(test.error || 'Ollama is not answering.');
            }
            await applyReady(base, 'ollama');
            const tags = Array.isArray(ollama?.models) ? ollama.models.filter(Boolean) : [];
            if (tags.length) {
                const story = tags[0];
                const fast = tags[1] || tags[0];
                await postJson(`${base}/api/settings/models/simple`, {
                    role: 'story',
                    provider: 'ollama',
                    model: story,
                });
                await postJson(`${base}/api/settings/models/simple`, {
                    role: 'fast',
                    provider: 'ollama',
                    model: fast,
                });
            }
            setStep('models');
            onReady?.();
        } catch (e) {
            setErr(e.message || 'Could not use Ollama.');
        } finally {
            setBusy(false);
        }
    };

    const other = OTHER_KEYS.find((row) => row.provider === otherProvider) || OTHER_KEYS[0];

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
                            <button type="button" className="et-setup-sheet__tile et-setup-sheet__tile--rec" onClick={() => { setErr(''); setStep('openrouter'); }}>
                                <span className="et-setup-sheet__tile-title">OpenRouter (recommended)</span>
                                <span className="et-setup-sheet__tile-hint">Fastest path. A free key is enough.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => { setErr(''); setStep('other'); }}>
                                <span className="et-setup-sheet__tile-title">I already have a key</span>
                                <span className="et-setup-sheet__tile-hint">Groq, OpenAI, Anthropic, and others.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => { setErr(''); setStep('local'); void probeLocal(); }}>
                                <span className="et-setup-sheet__tile-title">I run models on this PC</span>
                                <span className="et-setup-sheet__tile-hint">We&apos;ll detect Ollama if it is running.</span>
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
                            We&apos;ll use Ollama if it is running.
                            {' '}
                            <a className="et-setup-sheet__link" href="https://ollama.com/download" target="_blank" rel="noreferrer">Install Ollama</a>
                        </p>
                        {ollama?.ok ? (
                            <p className="et-setup-sheet__ok">
                                Ollama is ready
                                {ollama.models?.length ? ` · ${ollama.models.length} models` : ''}.
                            </p>
                        ) : (
                            <p className="et-setup-sheet__note">
                                Start Ollama, then check again.
                            </p>
                        )}
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('pick')}>Back</GhostButton>
                            <div style={{ display: 'flex', gap: '0.5rem' }}>
                                <GhostButton type="button" disabled={busy} onClick={() => probeLocal()}>Check again</GhostButton>
                                <PrimaryButton type="button" disabled={busy || !ollama?.ok} onClick={() => useOllama()}>
                                    {busy ? 'Connecting…' : 'Use this'}
                                </PrimaryButton>
                            </div>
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
                            <GhostButton type="button" onClick={() => setStep('next')}>Skip</GhostButton>
                            <PrimaryButton type="button" onClick={() => setStep('next')}>Continue</PrimaryButton>
                        </div>
                    </>
                ) : null}

                {step === 'next' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">You are set</h2>
                        <p className="et-setup-sheet__lead">
                            Pick where to go. You can always come back to Home.
                        </p>
                        <div className="et-setup-sheet__tiles">
                            <button type="button" className="et-setup-sheet__tile et-setup-sheet__tile--rec" onClick={() => finish(true, 'demo-ren')}>
                                <span className="et-setup-sheet__tile-title">Talk to Ren</span>
                                <span className="et-setup-sheet__tile-hint">A one-character story with memory — good first try.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => finish(true, 'demo-crossing')}>
                                <span className="et-setup-sheet__tile-title">Crossing Gate</span>
                                <span className="et-setup-sheet__tile-hint">A world scene with Jordan at the gate.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => finish(true, 'import-st')}>
                                <span className="et-setup-sheet__tile-title">Bring SillyTavern</span>
                                <span className="et-setup-sheet__tile-hint">Import cards, chats, and lore from your data folder.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => finish(true, 'import-card')}>
                                <span className="et-setup-sheet__tile-title">Import a card</span>
                                <span className="et-setup-sheet__tile-hint">One PNG or JSON character file.</span>
                            </button>
                        </div>
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" onClick={() => finish(true, 'home')}>Go to Home</GhostButton>
                        </div>
                    </>
                ) : null}
            </div>
        </div>
    );
}
