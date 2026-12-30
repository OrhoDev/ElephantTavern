import { useCallback, useEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import CustomSelect from '../components/ui/CustomSelect';
import SimpleModelPickers from '../components/SimpleModelPickers';
import { markTourDone } from './tourSteps';
import { KEY_SERVICES, keyKind } from '../utils/keyKind';
import { isValidPlayerLabel, saveTalkPrefs } from '../utils/talkPrefs';
import './setupSheet.css';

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

const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

const gigabytes = (bytes) => `${((Number(bytes) || 0) / 1e9).toFixed(1)} GB`;

function Progress({ label, percent = null }) {
    return (
        <div className="et-setup-sheet__progress" role="status">
            <span>{label}</span>
            {percent === null ? null : <progress max="100" value={percent} />}
        </div>
    );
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
    const [otherProvider, setOtherProvider] = useState('');
    const [connecting, setConnecting] = useState(false);
    const [doing, setDoing] = useState(null);
    const [pulled, setPulled] = useState(null);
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
    const onReadyRef = useRef(onReady);
    onReadyRef.current = onReady;
    const finishRef = useRef(finish);
    finishRef.current = finish;

    const loadLocal = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/settings/local/discover`);
            if (!r.ok) return null;
            const d = await r.json();
            setLocalInfo(d);
            setRuntime(d.runtime || null);
            return d;
        } catch {
            setLocalInfo({ servers: [], tiers: [], recommended: null });
            return null;
        }
    }, [base]);

    useEffect(() => {
        if (!open) return undefined;
        // Reset only when the sheet opens. Parent callbacks change after a
        // successful Save + Test (health refresh), and tying this to them
        // throws the user back to the first step.
        setStep('pick');
        setKeyValue('');
        setOtherProvider('');
        setConnecting(false);
        setDoing(null);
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

    useEffect(() => {
        if (!open || !connecting) return undefined;
        let live = true;
        (async () => {
            while (live) {
                await wait(1200);
                const now = await fetch(`${base}/api/connect/openrouter`).then((r) => r.json()).catch(() => null);
                if (!live || !now || now.state === 'waiting') continue;
                setConnecting(false);
                if (now.state === 'done') {
                    setStep('talk');
                    onReadyRef.current?.();
                } else if (now.error) setErr(now.error);
                return;
            }
        })();
        return () => { live = false; };
    }, [open, connecting, base]);

    if (!open) return null;

    const connectOpenRouter = async () => {
        setErr('');
        // Opened now, inside the click: later the browser would block it.
        const tab = window.open('', '_blank');
        try {
            const { url } = await postJson(`${base}/api/connect/openrouter`);
            if (tab) {
                tab.opener = null;
                tab.location.href = url;
            } else window.location.assign(url);
            setConnecting(true);
        } catch (e) {
            tab?.close();
            setErr(e.message || 'Could not open OpenRouter.');
        }
    };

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

    /** Everything a local model needs, one step after the other. */
    const setUpForMe = async () => {
        const wanted = localInfo?.recommended;
        if (!wanted) return;
        setBusy(true);
        setErr('');
        setSmoke(null);
        try {
            setDoing('Starting the model server');
            const start = () => postJson(`${base}/api/settings/local/start`, { beside: false });
            let started = await start();
            if (started.fetching) {
                setRuntime(started);
                await watchRuntime();
                started = await start();
            }
            if (started.error) throw new Error(started.error);
            const ready = (d) => (d?.servers || []).find((row) => row.kind === 'ollama' && (row.models || []).includes(wanted.tag));
            let info = await loadLocal();
            for (let i = 0; i < 15 && !(info?.servers || []).some((row) => row.kind === 'ollama'); i += 1) {
                await wait(1000);
                info = await loadLocal();
            }
            if (!ready(info)) {
                setDoing(`Downloading ${wanted.label}, about ${wanted.size_gb} GB`);
                await pullAndWait(wanted.tag);
                info = await loadLocal();
            }
            const server = ready(info);
            if (!server) throw new Error('The model was downloaded, but the server does not list it. Press Check again.');
            setDoing('Trying it out. The first answer can take a minute');
            await tryAndUse(server.id, wanted.tag);
        } catch (e) {
            setErr(e.message || 'That did not work. More ways has the single steps.');
        } finally {
            setDoing(null);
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

    const pullAndWait = async (tag) => {
        await postJson(`${base}/api/settings/local/pull`, { tag });
        const started = Date.now();
        for (;;) {
            const status = await fetch(`${base}/api/settings/local/pull`).then((r) => r.json());
            setPulled(status.percent ?? null);
            if (status.state === 'done') break;
            if (status.state === 'error' || status.state === 'cancelled') throw new Error(status.error || 'The download stopped.');
            if (Date.now() - started > 1000 * 60 * 180) throw new Error('The download is taking too long.');
            await wait(1500);
        }
        setPulled(null);
    };

    const pullTag = async (tag) => {
        setBusy(true);
        setErr('');
        try {
            await pullAndWait(tag);
            await loadLocal();
        } catch (e) {
            setErr(e.message || 'Could not download the model.');
        } finally {
            setBusy(false);
        }
    };

    const accept = async (serverId, model, structured, result) => {
        await postJson(`${base}/api/settings/local/accept`, { server_id: serverId, model, structured, smoke: result });
        setStep('talk');
        onReady?.();
    };

    /** Used at once when it can do every job. Otherwise the player picks who does the rest. */
    const tryAndUse = async (serverId, model) => {
        setSmokeSlow(false);
        const timer = window.setTimeout(() => setSmokeSlow(true), 15000);
        try {
            const result = {
                ...await postJson(`${base}/api/settings/local/smoke`, { server_id: serverId, model }), server_id: serverId, model,
            };
            setSmoke(result);
            if (!result.prose_ok) throw new Error(result.error || 'That model gave no usable answer. Try another one.');
            if (result.schema_ok) await accept(serverId, model, 'same', result);
        } finally {
            window.clearTimeout(timer);
            setSmokeSlow(false);
        }
    };

    const working = async (label, step, failed) => {
        setBusy(true);
        setErr('');
        setDoing(label);
        try {
            await step();
        } catch (e) {
            setErr(e.message || failed);
        } finally {
            setDoing(null);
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

    const found = keyKind(keyValue);
    const service = KEY_SERVICES.find((row) => row.provider === (found || otherProvider));
    const servers = localInfo?.servers || [];
    const hasModels = servers.some((row) => (row.models || []).length);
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
                        <p className="et-setup-sheet__lead">ElephantTavern needs a model to write the story. Pick one way.</p>
                        <div className="et-setup-sheet__tiles">
                            <button type="button" className="et-setup-sheet__tile et-setup-sheet__tile--rec" disabled={connecting} onClick={connectOpenRouter}>
                                <span className="et-setup-sheet__tile-title">{connecting ? 'Waiting for OpenRouter…' : 'Connect OpenRouter'}</span>
                                <span className="et-setup-sheet__tile-hint">
                                    {connecting
                                        ? 'Sign in and allow ElephantTavern in the other tab. This page goes on by itself.'
                                        : 'Easiest. Sign in on their page, with no key to copy. It has free models too.'}
                                </span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => { setErr(''); setConnecting(false); setStep('key'); }}>
                                <span className="et-setup-sheet__tile-title">I have a key</span>
                                <span className="et-setup-sheet__tile-hint">OpenAI, Anthropic, Google, DeepSeek, Groq, and others.</span>
                            </button>
                            <button type="button" className="et-setup-sheet__tile" onClick={() => { setConnecting(false); openLocal(); }}>
                                <span className="et-setup-sheet__tile-title">On this computer</span>
                                <span className="et-setup-sheet__tile-hint">Free and private. Needs a good graphics card and a download.</span>
                            </button>
                        </div>
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" onClick={() => finish(false)}>Skip for now</GhostButton>
                        </div>
                    </>
                ) : null}

                {step === 'key' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">Your key</h2>
                        <p className="et-setup-sheet__lead">Paste it. ElephantTavern saves it on this computer and sends it only to that service.</p>
                        <label className="et-setup-sheet__field">
                            <span>Key</span>
                            <input
                                className="et-setup-sheet__input"
                                type="password"
                                autoComplete="off"
                                autoFocus
                                value={keyValue}
                                onChange={(e) => setKeyValue(e.target.value)}
                                placeholder="Paste key…"
                            />
                        </label>
                        {found ? (
                            <p className="et-setup-sheet__note" role="status">This is a key for {service.label}.</p>
                        ) : keyValue.trim() ? (
                            <label className="et-setup-sheet__field">
                                <span>Which service is it for?</span>
                                <CustomSelect
                                    value={otherProvider}
                                    onChange={(v) => setOtherProvider(v)}
                                    placeholder="Pick the service"
                                    options={KEY_SERVICES.map((row) => ({ value: row.provider, label: row.label }))}
                                />
                            </label>
                        ) : null}
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('pick')}>Back</GhostButton>
                            <PrimaryButton type="button" disabled={busy || !service || !keyValue.trim()} onClick={() => saveAndTest(service.key, service.provider)}>
                                {busy ? 'Testing…' : 'Save + Test'}
                            </PrimaryButton>
                        </div>
                    </>
                ) : null}

                {step === 'local' ? (
                    <>
                        <h2 id="et-setup-title" className="et-setup-sheet__title">On this computer</h2>
                        {!localInfo ? <p className="et-setup-sheet__lead">Looking at this computer…</p> : null}
                        {hasModels ? <p className="et-setup-sheet__lead">Pick a model you already have.</p> : null}
                        {servers.map((server) => ((server.models || []).length ? (
                            <div key={server.id} className="et-setup-sheet__tiles">
                                <p className="et-setup-sheet__note">{server.label}</p>
                                {server.models.map((model) => (
                                    <button
                                        key={`${server.id}:${model}`}
                                        type="button"
                                        className="et-setup-sheet__tile"
                                        disabled={busy}
                                        onClick={() => working('Trying it out', () => tryAndUse(server.id, model), 'That model did not answer.')}
                                    >
                                        <span className="et-setup-sheet__tile-title">{model}</span>
                                    </button>
                                ))}
                            </div>
                        ) : null))}
                        {localInfo?.recommended ? (
                            <button type="button" className="et-setup-sheet__tile et-setup-sheet__tile--rec" disabled={busy} onClick={setUpForMe}>
                                <span className="et-setup-sheet__tile-title">Set it up for me</span>
                                <span className="et-setup-sheet__tile-hint">
                                    {localInfo.recommended.label} fits this computer. About {localInfo.recommended.size_gb} GB to download, once.
                                </span>
                            </button>
                        ) : localInfo && !hasModels ? (
                            <p className="et-setup-sheet__note">
                                This computer is too small for a model that writes well. Connect OpenRouter instead: it has free models.
                            </p>
                        ) : null}
                        {runtime?.state === 'fetching' || runtime?.state === 'extracting' ? (
                            <Progress
                                label={`Getting the model server, ${gigabytes(runtime.bytes)} of ${gigabytes(runtime.total)}`}
                                percent={runtime.total ? (100 * runtime.bytes) / runtime.total : null}
                            />
                        ) : doing ? <Progress label={doing} percent={pulled} /> : null}
                        {smokeSlow ? <p className="et-setup-sheet__note">Still working. Without a graphics card this can take a few minutes.</p> : null}
                        {smoke?.prose_ok && !smoke.schema_ok ? (
                            <>
                                <p className="et-setup-sheet__note">
                                    {smoke.model} writes, but cannot fill in the world&apos;s records. Who should do that?
                                </p>
                                <div className="et-setup-sheet__actions">
                                    {[['small', 'A small second model'], ['cloud', 'A service with a key'], ['degraded', 'This one, with gaps']].map(([kind, label]) => (
                                        <GhostButton
                                            key={kind}
                                            type="button"
                                            disabled={busy}
                                            onClick={() => working('Saving', () => accept(smoke.server_id, smoke.model, kind, smoke), 'Could not use that model.')}
                                        >
                                            {label}
                                        </GhostButton>
                                    ))}
                                </div>
                            </>
                        ) : null}
                        {err ? <p className="et-setup-sheet__err">{err}</p> : null}
                        <details className="et-setup-sheet__more">
                            <summary>More ways</summary>
                            <p className="et-setup-sheet__note">{localInfo?.folder_note}</p>
                            {localInfo?.official_hint ? <p className="et-setup-sheet__note">{localInfo.official_hint}</p> : null}
                            <label className="et-setup-sheet__field">
                                <span>Address of a server on this computer (LM Studio, llama.cpp, …)</span>
                                <input
                                    className="et-setup-sheet__input"
                                    value={customUrl}
                                    onChange={(e) => setCustomUrl(e.target.value)}
                                    placeholder="http://127.0.0.1:1234"
                                />
                            </label>
                            <div className="et-setup-sheet__actions">
                                <GhostButton type="button" disabled={busy} onClick={saveCustomUrl}>Use this address</GhostButton>
                                <GhostButton type="button" disabled={busy} onClick={() => startOurs(false)}>Only start the server</GhostButton>
                                <GhostButton type="button" disabled={busy} onClick={() => startOurs(true)}>Run our Ollama beside yours</GhostButton>
                                <GhostButton type="button" disabled={busy} onClick={() => startKobold('nocuda')}>Get KoboldCpp</GhostButton>
                                <GhostButton type="button" disabled={busy} onClick={() => startKobold('cuda')}>KoboldCpp for NVIDIA</GhostButton>
                                {localInfo?.recommended ? (
                                    <GhostButton type="button" disabled={busy} onClick={() => pullTag(localInfo.recommended.tag)}>
                                        Only download {localInfo.recommended.tag}
                                    </GhostButton>
                                ) : null}
                            </div>
                        </details>
                        <div className="et-setup-sheet__actions">
                            <GhostButton type="button" disabled={busy} onClick={() => setStep('pick')}>Back</GhostButton>
                            <GhostButton type="button" disabled={busy} onClick={() => loadLocal()}>Check again</GhostButton>
                            {runtime?.state === 'fetching' ? (
                                <GhostButton type="button" onClick={cancelRuntime}>Cancel download</GhostButton>
                            ) : pulled !== null ? (
                                <GhostButton type="button" onClick={() => void postJson(`${base}/api/settings/local/pull/cancel`)}>Cancel download</GhostButton>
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
