import { useCallback, useEffect, useState } from 'react';
import CustomSelect from './ui/CustomSelect';
import GhostButton from './ui/GhostButton';
import PrimaryButton from './ui/PrimaryButton';
import { Icons } from './ui/Icons';
import ProseMarkersFields from './play/ProseMarkersFields';
import LookFields from './settings/LookFields';
import BackupsPanel from './BackupsPanel';
import PhoneAccess from './PhoneAccess';
import PromptLibraryFields from './play/PromptLibraryFields';
import PromptGuidePanel from './settings/PromptGuidePanel';
import { useNotifications } from '../context/NotificationContext';
import {
    providerOptions,
    taskGuide,
} from '../utils/modelGuide';
import {
    useProviderModelCatalog,
    modelOptionsFromCatalog,
    catalogPricingPer1k,
} from '../hooks/useProviderModelCatalog';

const PRICE_PER_1K = {
    'anthropic:claude-sonnet-4-6':           [0.003,  0.015],
    'anthropic:claude-haiku-4-5-20251001':   [0.00025, 0.00125],
    'openai:gpt-4o':                         [0.0025, 0.010],
    'openai:gpt-4o-mini':                    [0.00015, 0.0006],
    'groq:openai/gpt-oss-120b':              [0.00015, 0.0006],
    'groq:openai/gpt-oss-20b':               [0.0001, 0.0005],
    'groq:qwen/qwen3.6-27b':                 [0.00015, 0.0006],
    'groq:llama-3.3-70b-versatile':          [0.00059, 0.00079],
    'groq:llama-3.1-8b-instant':             [0.00005, 0.00008],
    'gemini:gemini-3.6-flash':               [0.0015, 0.0075],
    'gemini:gemini-3.5-flash':               [0.00015, 0.0006],
    'gemini:gemini-3.5-flash-lite':          [0.000075, 0.0003],
    'gemini:gemini-3.1-flash-lite':          [0.000075, 0.0003],
    'gemini:gemini-3.1-flash-lite-preview':  [0.000075, 0.0003],
    'gemini:gemini-3.1-pro-preview':         [0.00125, 0.005],
    'gemini:gemini-3-flash-preview':         [0.00015, 0.0006],
    'gemini:gemini-3-pro-preview':           [0.00125, 0.005],
    'gemini:gemini-2.5-flash':               [0.00015, 0.0006],
    'gemini:gemini-2.5-flash-lite':          [0.000075, 0.0003],
    'gemini:gemini-2.5-pro':                 [0.00125, 0.005],
    'cerebras:gpt-oss-120b':                 [0,       0],
    'sambanova:Meta-Llama-3.3-70B-Instruct': [0,       0],
    'openrouter:google/gemma-4-31b-it:free': [0, 0],
    'openrouter:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free': [0, 0],
    'openrouter:liquid/lfm-3-1.7b:free': [0, 0],
    'mistral:mistral-small-latest':          [0,       0],
    'github_models:openai/gpt-4o-mini':      [0,       0],
    'cohere:command-a-plus-05-2026':         [0,       0],
    'ollama:*':                              [0,       0],
};

const TASK_TOKENS = {
    narrator:   { input: 1800, output: 350 },
    intent:     { input: 800,  output: 200 },
    referee:    { input: 500,  output: 50  },
    classifier: { input: 200,  output: 30  },
    analyst:    { input: 600,  output: 150 },
    architect:  { input: 600,  output: 200 },
    world_event: { input: 200, output: 80 },
    style_steering: { input: 600, output: 150 },
};

const VISIBLE_TASKS = [
    'narrator', 'intent', 'referee', 'classifier', 'analyst', 'architect',
    'world_event', 'style_steering',
];

const TASK_LABELS = {
    narrator: 'Narrator',
    intent: 'Intent (NPC)',
    referee: 'Referee',
    classifier: 'Classifier',
    analyst: 'Analyst',
    architect: 'Generate with AI',
    world_event: 'Off-screen beats',
    style_steering: 'Style notes',
};

const ALLOWED_PROVIDERS = [
    'cerebras', 'groq', 'sambanova', 'openrouter', 'mistral', 'github_models', 'cohere',
    'deepseek', 'qwen', 'gemini', 'ollama', 'anthropic', 'openai',
];
const CUSTOM_MODEL_VALUE = '__custom__';

function effectiveOrRoute(assignment) {
    const primary = String(assignment?.model || '').trim();
    const raw = Array.isArray(assignment?.or_model_route) ? assignment.or_model_route : [];
    const route = raw.map((s) => String(s || '').trim()).filter(Boolean);
    if (route.length) return route;
    return primary ? [primary] : [];
}

function assignmentWithModel(assignment, nextModel) {
    const model = String(nextModel || '').trim();
    const route = effectiveOrRoute(assignment);
    if (String(assignment?.provider || '').toLowerCase() !== 'openrouter') {
        return { ...assignment, model, or_model_route: [] };
    }
    if (route.length <= 1) {
        return { ...assignment, model, or_model_route: [] };
    }
    const nextRoute = [...route];
    nextRoute[0] = model;
    return { ...assignment, model, or_model_route: nextRoute };
}

function orAltSlugsFromAssignment(assignment) {
    return effectiveOrRoute(assignment).slice(1);
}

function assignmentWithOrAltText(assignment, text) {
    const primary = String(assignment.model || '').trim();
    const alts = String(text || '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
    if (String(assignment.provider || '').toLowerCase() !== 'openrouter' || !primary) {
        return assignment;
    }
    if (primary === 'openrouter/auto' || !alts.length) {
        return { ...assignment, or_model_route: [] };
    }
    const route = [primary, ...alts.filter((s) => s !== primary)];
    return { ...assignment, model: route[0], or_model_route: route.length > 1 ? route : [] };
}

function modelPresetsForProvider(config, provider, task) {
    const p = String(provider || '').toLowerCase();
    const role = task === 'narrator' ? 'story' : 'fast';
    const otherRole = role === 'story' ? 'fast' : 'story';
    const out = [];
    const add = (model) => {
        const id = String(model || '').trim();
        if (id && !out.includes(id)) out.push(id);
    };
    add(config?.provider_defaults?.[role]?.[p]);
    add(config?.provider_defaults?.[otherRole]?.[p]);
    for (const source of [config, config?.live]) {
        for (const chain of Object.values(source || {})) {
            if (!Array.isArray(chain?.assignments)) continue;
            for (const a of chain.assignments) {
                if (String(a?.provider || '').toLowerCase() === p) add(a.model);
            }
        }
    }
    return out;
}

function defaultModelForProvider(config, provider, task) {
    return modelPresetsForProvider(config, provider, task)[0] || '';
}

function validateAssignments(task, assignments) {
    if (!Array.isArray(assignments) || assignments.length === 0) {
        return 'At least one assignment is required.';
    }
    for (let i = 0; i < assignments.length; i += 1) {
        const a = assignments[i] || {};
        const rank = i + 1;
        const provider = String(a.provider || '').trim().toLowerCase();
        const model = String(a.model || '').trim();
        const maxTokens = Number(a.max_tokens);
        const temperature = Number(a.temperature);

        if (!ALLOWED_PROVIDERS.includes(provider)) {
            return `Assignment ${rank}: provider must be one of ${ALLOWED_PROVIDERS.join(', ')}.`;
        }
        if (!model) {
            return `Assignment ${rank}: choose or enter a model.`;
        }
        if (!Number.isFinite(maxTokens) || maxTokens < 0 || maxTokens > 32000) {
            return `Assignment ${rank}: max tokens must be between 0 and 32000.`;
        }
        if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
            return `Assignment ${rank}: temperature must be between 0 and 2.`;
        }
    }
    return '';
}

const EMBEDDING_PROVIDERS = [
    { id: 'auto', label: 'Auto' },
    { id: 'bundled', label: 'Built-in' },
    { id: 'ollama', label: 'Ollama' },
    { id: 'openai', label: 'OpenAI' },
    { id: 'gemini', label: 'Gemini' },
];

const EMBEDDING_MODEL_DEFAULTS = {
    auto: '',
    bundled: 'nomic-embed-text-v1.5-Q',
    ollama: 'nomic-embed-text',
    openai: 'text-embedding-3-small',
    gemini: 'gemini-embedding-001',
};

const EMBEDDING_PROVIDER_SHORT = {
    openai: 'OpenAI',
    gemini: 'Gemini',
    ollama: 'Ollama',
};

function shortEmbeddingModelKey(modelKey) {
    if (!modelKey || typeof modelKey !== 'string') return modelKey || '';
    const sep = modelKey.indexOf(':');
    if (sep === -1) return modelKey;
    const provider = modelKey.slice(0, sep);
    const model = modelKey.slice(sep + 1);
    if (model === '*') return EMBEDDING_PROVIDER_SHORT[provider] || provider;
    return model;
}

function embeddingHealthSummary(health) {
    if (!health) return null;
    const dims = health.dimensions || health.expected_dimensions;
    const model = health.model || shortEmbeddingModelKey(health.model_key);
    const fallbacks = Array.isArray(health.chain) && health.chain.length > 1
        ? health.chain.slice(1).map(shortEmbeddingModelKey).join(', ')
        : '';
    return {
        available: !!health.available,
        model,
        dims,
        fallbacks,
    };
}

function modelKey(provider, model) {
    if (provider === 'ollama') return 'ollama:*';
    return `${provider}:${model}`;
}

function estimateCost(assignment, catalog) {
    const live = catalog ? catalogPricingPer1k(catalog, assignment.model) : null;
    if (live) {
        return { ip: live[0], op: live[1] };
    }
    const key = modelKey(assignment.provider, assignment.model);
    const [ip, op] = PRICE_PER_1K[key] || [0, 0];
    return { ip, op };
}

function taskCost(task, assignment, catalog) {
    const tokens = TASK_TOKENS[task] || { input: 0, output: 0 };
    const { ip, op } = estimateCost(assignment, catalog);
    return tokens.input * ip / 1000 + tokens.output * op / 1000;
}

function fmt$(n) {
    if (n === 0) return '$0.000';
    if (n < 0.001) return `<$0.001`;
    return `$${n.toFixed(3)}`;
}

function assignmentIsLocal(assignment, localMode) {
    if (localMode) return true;
    return String(assignment?.provider || '').toLowerCase() === 'ollama';
}

function assignmentCostLabel(task, assignment, localMode, catalog) {
    if (assignmentIsLocal(assignment, localMode)) return { kind: 'local', text: 'local' };
    const cost = taskCost(task, assignment, catalog);
    if (cost === 0) return { kind: 'free', text: '$0' };
    return { kind: 'paid', text: fmt$(cost) };
}

function routingTaskSource(config) {
    if (config?.live && typeof config.live === 'object' && (
        config.routing_mode === 'local' || config.display_live
    )) {
        return config.live;
    }
    return config || {};
}

function AssignmentRow({
    a,
    idx,
    config,
    task,
    onChange,
    onRemove,
    canRemove,
    catalog,
    catalogLoading,
    onRefreshCatalog,
}) {
    const provider = String(a.provider || 'ollama');
    // Text as typed: parsing it back on every key would eat the comma.
    const [orAltText, setOrAltText] = useState(null);
    const presets = modelPresetsForProvider(config, provider, task);
    const model = String(a.model || '');
    const catalogEntry = catalog || null;
    const catalogReady = Boolean(catalogEntry?.models?.length);
    const modelOptions = modelOptionsFromCatalog(
        catalogEntry,
        presets,
        model,
        { customValue: CUSTOM_MODEL_VALUE },
    );
    const knownIds = modelOptions.map((o) => o.value).filter((v) => v !== CUSTOM_MODEL_VALUE);
    const isCustomModel = model !== '' && !knownIds.includes(model);
    const modelSelectValue = isCustomModel ? CUSTOM_MODEL_VALUE : (model || presets[0] || CUSTOM_MODEL_VALUE);
    const orRoute = effectiveOrRoute(a);
    const showOrAlt = provider === 'openrouter' && orRoute[0] && orRoute[0] !== 'openrouter/auto';

    useEffect(() => {
        void onRefreshCatalog?.(provider, { refresh: false });
    }, [provider, onRefreshCatalog]);

    const modelPlaceholder = catalogLoading && !catalogReady
        ? 'Loading models…'
        : 'Select model…';

    return (
        <>
            <div className="et-ms-assign-row">
                <span className="et-ms-assign-rank">{idx === 0 ? 'Primary' : `Fallback ${idx}`}</span>
                <CustomSelect
                    className="et-ms-provider-select"
                    value={provider}
                    listMinWidth="11rem"
                    listClassName="et-combobox__list--ms-provider"
                    onChange={(nextProvider) => {
                        onChange({
                            ...a,
                            provider: nextProvider,
                            model: defaultModelForProvider(config, nextProvider, task),
                            or_model_route: [],
                        });
                    }}
                    options={providerOptions()}
                />
                <div className="et-ms-model-cell et-ms-model-cell--inline">
                    <CustomSelect
                        className="et-ms-model-select"
                        value={modelSelectValue}
                        searchable
                        sortOptions={provider !== 'openrouter'}
                        listMinWidth="20rem"
                        listMaxHeight={480}
                        listClassName="et-combobox__list--ms-model"
                        placeholder={modelPlaceholder}
                        onChange={(next) => {
                            if (next === CUSTOM_MODEL_VALUE) {
                                onChange({ ...a, model: '' });
                                return;
                            }
                            onChange(assignmentWithModel(a, next));
                        }}
                        options={modelOptions}
                    />
                    {(modelSelectValue === CUSTOM_MODEL_VALUE || !model) ? (
                        <input
                            className="et-ms-input et-ms-input--model"
                            value={model}
                            onChange={(e) => onChange(assignmentWithModel(a, e.target.value))}
                            placeholder="model id"
                            spellCheck={false}
                        />
                    ) : null}
                </div>
                <input
                    className="et-ms-input et-ms-input--narrow"
                    type="number"
                    min={0}
                    max={32000}
                    value={a.max_tokens}
                    onChange={(e) => onChange({ ...a, max_tokens: parseInt(e.target.value, 10) || 0 })}
                    title="Max output tokens. 0 means no cap."
                    aria-label="Max output tokens"
                />
                <input
                    className="et-ms-input et-ms-input--narrow"
                    type="number"
                    min={0}
                    max={2}
                    step={0.05}
                    value={a.temperature}
                    onChange={(e) => onChange({ ...a, temperature: parseFloat(e.target.value) || 0 })}
                    title="Temperature"
                    aria-label="Temperature"
                />
                {canRemove ? (
                    <GhostButton
                        className="et-ms-remove-btn"
                        onClick={onRemove}
                        title="Remove fallback"
                    >
                        ✕
                    </GhostButton>
                ) : (
                    <span className="et-ms-assign-spacer" aria-hidden />
                )}
            </div>
            {showOrAlt ? (
                <div className="et-ms-or-alt-row">
                    <span className="et-ms-assign-rank et-ms-assign-rank--muted">OR alts</span>
                    <input
                        className="et-ms-input et-ms-input--model et-ms-or-alt-input"
                        value={orAltText ?? orAltSlugsFromAssignment(a).join(', ')}
                        onChange={(e) => {
                            setOrAltText(e.target.value);
                            onChange(assignmentWithOrAltText(a, e.target.value));
                        }}
                        onBlur={() => setOrAltText(null)}
                        placeholder="comma-separated slugs (same request)"
                        spellCheck={false}
                    />
                </div>
            ) : null}
        </>
    );
}

const KEY_ORDER = [
    'OPENAI_API_KEY',
    'ANTHROPIC_API_KEY',
    'GEMINI_API_KEY',
    'OPENROUTER_API_KEY',
    'GROQ_API_KEY',
    'MISTRAL_API_KEY',
    'CEREBRAS_API_KEY',
    'SAMBANOVA_API_KEY',
    'COHERE_API_KEY',
    'DEEPSEEK_API_KEY',
    'QWEN_API_KEY',
    'QWEN_BASE_URL',
    'GITHUB_MODELS_TOKEN',
    'ELEVENLABS_API_KEY',
    'OLLAMA_BASE_URL',
];

function providerStatusFromKeys(keysData, testFailures = {}) {
    const status = {
        cerebras: { state: 'missing', detail: 'No API key.' },
        groq: { state: 'missing', detail: 'No API key.' },
        sambanova: { state: 'missing', detail: 'No API key.' },
        openrouter: { state: 'missing', detail: 'No API key.' },
        mistral: { state: 'missing', detail: 'No API key.' },
        github_models: { state: 'missing', detail: 'No API key.' },
        cohere: { state: 'missing', detail: 'No API key.' },
        deepseek: { state: 'missing', detail: 'No API key.' },
        qwen: { state: 'missing', detail: 'No API key.' },
        gemini: { state: 'missing', detail: 'No API key.' },
        anthropic: { state: 'missing', detail: 'No API key.' },
        openai: { state: 'missing', detail: 'No API key.' },
        ollama: { state: 'untested', detail: 'Not tested.' },
    };
    if (!keysData) return status;

    const byProvider = {};
    Object.values(keysData).forEach((row) => {
        if (row?.provider) byProvider[row.provider] = row;
    });

    ALLOWED_PROVIDERS.forEach((p) => {
        const row = byProvider[p] || {};
        const test = testFailures[p];
        if (p !== 'ollama' && !row.set) {
            status[p] = { state: 'missing', detail: 'No API key.' };
            return;
        }
        if (test?.ok) {
            status[p] = {
                state: test.warning ? 'warn' : 'ok',
                detail: test.warning || 'Connected.',
            };
            return;
        }
        if (test && !test.ok) {
            status[p] = {
                state: 'fail',
                detail: test.error || 'Connection failed.',
            };
            return;
        }
        const skip = String(row.skip_label || '').trim();
        if (skip) {
            status[p] = { state: 'fail', detail: skip };
            return;
        }
        status[p] = {
            state: 'untested',
            detail: 'Not tested.',
        };
    });
    return status;
}

const PROVIDER_DISPLAY = {
    anthropic: 'Anthropic',
    openai: 'OpenAI',
    groq: 'Groq',
    gemini: 'Google AI Studio',
    ollama: 'Ollama',
};

function formatTestResult(result) {
    if (!result) return null;
    if (result.ok && result.warning) return { kind: 'warn', text: `⚠ ${result.warning}` };
    if (result.ok) {
        if (result.model_count != null) return { kind: 'ok', text: `✓ Connected (${result.model_count} models)` };
        if (result.model) return { kind: 'ok', text: `✓ Connected` };
        return { kind: 'ok', text: '✓ Connected' };
    }
    return { kind: 'err', text: `✗ ${result.error || 'Failed'}` };
}

function ApiKeysSection({ apiBase, onKeysChanged, onTestResult, hideTitle = false }) {
    const { notify } = useNotifications();
    const [keys, setKeys] = useState(null);
    const [editing, setEditing] = useState(null);
    const [draft, setDraft] = useState('');
    const [confirmClear, setConfirmClear] = useState(null);
    const [testing, setTesting] = useState({});
    const [testFlash, setTestFlash] = useState({});
    const [testingAll, setTestingAll] = useState(false);
    const [saveError, setSaveError] = useState('');
    const [dataFolder, setDataFolder] = useState('');
    const [openingFolder, setOpeningFolder] = useState(false);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${apiBase}/api/keys`);
            if (!r.ok) throw new Error('Failed to load keys');
            const data = await r.json();
            setKeys(data);
            onKeysChanged?.(data);
        } catch {
            setKeys({});
            onKeysChanged?.({});
        }
    }, [apiBase, onKeysChanged]);

    useEffect(() => { load(); }, [load]);

    useEffect(() => {
        let cancelled = false;
        fetch(`${apiBase}/api/settings/data-folder`)
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (!cancelled && data?.path) setDataFolder(String(data.path));
            })
            .catch(() => {});
        return () => { cancelled = true; };
    }, [apiBase]);

    const openDataFolder = async () => {
        setOpeningFolder(true);
        try {
            const r = await fetch(`${apiBase}/api/settings/data-folder/open`, { method: 'POST' });
            const data = await r.json().catch(() => ({}));
            if (data?.path) setDataFolder(String(data.path));
            if (!r.ok || data?.opened === false) {
                notify('Could not open the data folder', 'error');
            }
        } catch {
            notify('Could not open the data folder', 'error');
        } finally {
            setOpeningFolder(false);
        }
    };

    const flashTest = (provider, result) => {
        onTestResult?.(provider, result);
        setTestFlash((f) => ({ ...f, [provider]: formatTestResult(result) }));
        setTimeout(() => {
            setTestFlash((f) => {
                const next = { ...f };
                delete next[provider];
                return next;
            });
        }, 3000);
    };

    const runTest = async (provider) => {
        setTesting((t) => ({ ...t, [provider]: true }));
        try {
            const r = await fetch(`${apiBase}/api/keys/test/${provider}`, { method: 'POST' });
            const d = await r.json();
            flashTest(provider, d);
            if (!d?.ok) await load();
        } catch (e) {
            flashTest(provider, { ok: false, error: e.message });
        } finally {
            setTesting((t) => ({ ...t, [provider]: false }));
        }
    };

    const runTestAll = async () => {
        setTestingAll(true);
        try {
            const r = await fetch(`${apiBase}/api/keys/test/all`, { method: 'POST' });
            const d = await r.json();
            Object.entries(d).forEach(([p, res]) => flashTest(p, res));
            if (Object.values(d).some((res) => res && res.ok === false)) await load();
        } finally {
            setTestingAll(false);
        }
    };

    const saveKey = async (keyName, value) => {
        setSaveError('');
        const r = await fetch(`${apiBase}/api/keys/${keyName}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ value }),
        });
        if (!r.ok) {
            const d = await r.json().catch(() => ({}));
            throw new Error(d.detail || 'Save failed');
        }
        setEditing(null);
        setDraft('');
        await load();
        notify('API key saved', 'success');
    };

    const handleSaveKey = (keyName, value) => {
        saveKey(keyName, value).catch((err) => {
            setSaveError(err?.message || 'Save failed');
            notify(err?.message || 'Could not save API key', 'error');
        });
    };

    const clearKey = async (keyName) => {
        setSaveError('');
        try {
            const r = await fetch(`${apiBase}/api/keys/${keyName}`, { method: 'DELETE' });
            if (!r.ok) {
                const d = await r.json().catch(() => ({}));
                throw new Error(d.detail || 'Could not clear API key');
            }
        } catch (err) {
            setSaveError(err?.message || 'Could not clear API key');
            notify(err?.message || 'Could not clear API key', 'error');
            return;
        } finally {
            setConfirmClear(null);
        }
        await load();
        notify('API key cleared', 'success');
    };

    if (!keys) return <p className="et-ms-loading">Loading API keys…</p>;

    return (
        <div className="et-ms-keys">
            {!hideTitle ? <h3 className="et-ms-section-title">API keys</h3> : null}
            {saveError ? (
                <p className="et-ms-keys-hint et-ms-keys-hint--warn">{saveError}</p>
            ) : null}
            <div className="et-ms-keys-table">
                <div className="et-ms-keys-header">
                    <span>Provider</span>
                    <span>Key / URL</span>
                    <span>Actions</span>
                    <span>Status</span>
                </div>
                {KEY_ORDER.map((keyName) => {
                    const row = keys[keyName] || {};
                    const provider = row.provider || '';
                    const isUrl = keyName === 'OLLAMA_BASE_URL' || keyName === 'QWEN_BASE_URL';
                    const urlPlaceholder = keyName === 'QWEN_BASE_URL'
                        ? 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1'
                        : 'http://localhost:11434';
                    const canTest = keyName !== 'QWEN_BASE_URL';
                    const isEditing = editing === keyName;
                    const isConfirming = confirmClear === keyName;
                    const flash = testFlash[provider];
                    const skipText = String(row.skip_label || '').trim();
                    const statusKind = flash?.kind || (skipText ? 'err' : (row.set || isUrl ? 'idle' : 'muted'));
                    const statusText = flash?.text || skipText || (row.set || isUrl ? '○ Ready' : '○ Not set');

                    return (
                        <div className="et-ms-keys-row" key={keyName}>
                            <span className="et-ms-keys-label">{row.label || keyName}</span>
                            <span className="et-ms-keys-value">
                                {isEditing ? (
                                    <input
                                        className="et-ms-input et-ms-keys-input"
                                        type={isUrl ? 'text' : 'password'}
                                        value={draft}
                                        onChange={(e) => setDraft(e.target.value)}
                                        onKeyDown={(e) => {
                                            if (e.key === 'Enter' && draft.trim()) {
                                                handleSaveKey(keyName, draft);
                                            }
                                            if (e.key === 'Escape') {
                                                setEditing(null);
                                                setDraft('');
                                            }
                                        }}
                                        placeholder={isUrl ? urlPlaceholder : 'Paste API key…'}
                                        autoFocus
                                    />
                                ) : (
                                    <button
                                        type="button"
                                        className="et-ms-keys-preview-btn"
                                        onClick={() => {
                                            setEditing(keyName);
                                            setDraft(isUrl ? (row.preview || urlPlaceholder) : '');
                                        }}
                                        title={row.set || isUrl ? 'Click to edit' : 'Click to set'}
                                    >
                                        {row.set || isUrl ? (row.preview || '-') : 'not configured'}
                                    </button>
                                )}
                            </span>
                            <span className="et-ms-keys-actions">
                                {isEditing ? (
                                    <>
                                        <GhostButton
                                            className="et-ms-keys-action et-btn--primary"
                                            onClick={() => {
                                                if (draft.trim()) handleSaveKey(keyName, draft);
                                            }}
                                        >
                                            Save
                                        </GhostButton>
                                        <GhostButton
                                            className="et-ms-keys-action"
                                            onClick={() => { setEditing(null); setDraft(''); }}
                                        >
                                            Cancel
                                        </GhostButton>
                                    </>
                                ) : (
                                    <>
                                        {canTest ? (
                                        <GhostButton
                                            className="et-ms-keys-action"
                                            onClick={() => runTest(provider)}
                                            disabled={testing[provider] || testingAll}
                                        >
                                            {testing[provider] ? '…' : 'Test'}
                                        </GhostButton>
                                        ) : null}
                                        {row.set && !isUrl ? (
                                            isConfirming ? (
                                                <>
                                                    <span className="et-ms-keys-confirm">Remove?</span>
                                                    <GhostButton className="et-ms-keys-action" onClick={() => clearKey(keyName)}>Yes</GhostButton>
                                                    <GhostButton className="et-ms-keys-action" onClick={() => setConfirmClear(null)}>No</GhostButton>
                                                </>
                                            ) : (
                                                <GhostButton className="et-ms-keys-action" onClick={() => setConfirmClear(keyName)}>Clear</GhostButton>
                                            )
                                        ) : !row.set ? (
                                            <GhostButton
                                                className="et-ms-keys-action"
                                                onClick={() => { setEditing(keyName); setDraft(isUrl ? (row.preview || urlPlaceholder) : ''); }}
                                            >
                                                Set
                                            </GhostButton>
                                        ) : null}
                                    </>
                                )}
                            </span>
                            <span className={`et-ms-keys-status et-ms-keys-status--${statusKind}`} title={skipText || undefined}>
                                {statusText}
                            </span>
                        </div>
                    );
                })}
            </div>
            <div className="et-ms-editor-actions">
                <GhostButton onClick={runTestAll} disabled={testingAll}>
                    {testingAll ? 'Testing all…' : 'Test all providers'}
                </GhostButton>
                <GhostButton onClick={openDataFolder} disabled={openingFolder}>
                    {openingFolder ? 'Opening…' : 'Open data folder'}
                </GhostButton>
            </div>
            {dataFolder ? (
                <p className="et-ms-data-folder" title={dataFolder}>
                    Saves, worlds, and keys: {dataFolder}
                </p>
            ) : null}
        </div>
    );
}

function TaskRow({
    task,
    chain,
    config,
    onSaved,
    onReset,
    apiBase,
    providerKeyStatus,
    localMode = false,
    catalogs,
    fetchCatalog,
    catalogLoading,
}) {
    const { notify } = useNotifications();
    const [assignments, setAssignments] = useState(chain.assignments);
    const [open, setOpen] = useState(false);
    const [saving, setSaving] = useState(false);
    const [msg, setMsg] = useState('');

    const primary = assignments[0] || {};
    const primaryCatalog = catalogs?.[String(primary.provider || '').toLowerCase()];
    const costLabel = assignmentCostLabel(task, primary, localMode, primaryCatalog);
    const provKey = primary.provider === 'ollama' ? 'ollama' : (primary.provider || '');
    const providerHealth = providerKeyStatus?.[provKey] || { state: 'untested', detail: undefined };
    const keyStatus = providerHealth.state;
    const providerTip = providerHealth.detail;
    const showHealth =
        keyStatus === 'missing' || keyStatus === 'warn' || keyStatus === 'fail';

    useEffect(() => { setAssignments(chain.assignments); }, [chain]);

    const save = async () => {
        const validationErr = validateAssignments(task, assignments);
        if (validationErr) {
            setMsg(`Error: ${validationErr}`);
            return;
        }
        setSaving(true);
        setMsg('');
        try {
            const r = await fetch(`${apiBase}/api/settings/models/${task}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ assignments }),
            });
            const d = await r.json();
            if (d.error) { setMsg(`Error: ${d.error}`); }
            else {
                setMsg('');
                onSaved();
                notify('Model routing saved', 'success');
            }
        } catch (e) {
            setMsg(`Error: ${e.message}`);
        } finally {
            setSaving(false);
        }
    };

    const reset = async () => {
        setSaving(true);
        try {
            await fetch(`${apiBase}/api/settings/models/${task}/reset`, { method: 'POST' });
            setMsg('');
            onReset();
            notify('Reset to default', 'success');
        } finally {
            setSaving(false);
        }
    };

    const costText = costLabel.kind === 'local'
        ? 'local'
        : costLabel.kind === 'free'
            ? '$0'
            : costLabel.text;

    return (
        <div className={`et-ms-task-row${open ? ' et-ms-task-row--open' : ''}`}>
            <button
                type="button"
                className="et-ms-task-head"
                onClick={() => setOpen((value) => !value)}
                aria-expanded={open}
            >
                <Icons.ChevronRight
                    className={`et-select-arrow et-ms-task-arrow${open ? ' et-select-arrow--open' : ''}`}
                    aria-hidden
                />
                <span className="et-ms-task-label">
                    {TASK_LABELS[task] || task}
                    {showHealth ? (
                        <span className="et-ms-provider-warn" title={providerTip || undefined} aria-hidden>
                            {keyStatus === 'fail' ? ' ✕' : ' ⚠'}
                        </span>
                    ) : null}
                </span>
                <span className="et-ms-task-model">
                    <span className="et-ms-task-model__name">{primary.model || '—'}</span>
                </span>
                <span className="et-ms-task-fallbacks">{primary.provider || ''}</span>
                <span className="et-ms-task-cost">
                    {costLabel.kind === 'paid' ? costText : <span className="et-ms-free">{costText}</span>}
                </span>
            </button>
            {open ? (
            <div className="et-ms-task-editor">
                {taskGuide(task)?.user ? (
                    <p className="et-ms-msg">{taskGuide(task).user}</p>
                ) : null}
                <div className="et-ms-assign-head" aria-hidden>
                    <span />
                    <span>Provider</span>
                    <span>Model</span>
                    <span>Max</span>
                    <span>Temp</span>
                    <span />
                </div>
                {assignments.map((a, i) => (
                    <AssignmentRow
                        key={i}
                        a={a}
                        idx={i}
                        config={config}
                        task={task}
                        catalog={catalogs?.[String(a.provider || '').toLowerCase()]}
                        catalogLoading={catalogLoading?.[String(a.provider || '').toLowerCase()]}
                        onRefreshCatalog={fetchCatalog}
                        onChange={(updated) =>
                            setAssignments((prev) => prev.map((x, j) => (j === i ? updated : x)))
                        }
                        onRemove={() =>
                            setAssignments((prev) => prev.filter((_, j) => j !== i))
                        }
                        canRemove={i > 0}
                    />
                ))}
                <div className="et-ms-editor-actions">
                    <GhostButton
                        className="et-ms-add-btn"
                        disabled={localMode}
                        onClick={() =>
                            setAssignments((prev) => [
                                ...prev,
                                {
                                    provider: 'gemini',
                                    model: defaultModelForProvider(config, 'gemini', task),
                                    max_tokens: 512,
                                    temperature: 0.1,
                                    or_model_route: [],
                                },
                            ])
                        }
                    >
                        + Add provider fallback
                    </GhostButton>
                    <GhostButton onClick={reset} disabled={saving || localMode}>Reset default</GhostButton>
                    <PrimaryButton onClick={save} disabled={saving || localMode}>
                        {saving ? 'Saving…' : 'Save'}
                    </PrimaryButton>
                    {msg ? <span className="et-ms-msg">{msg}</span> : null}
                </div>
            </div>
            ) : null}
        </div>
    );
}

function BudgetSection({
    apiBase,
    embedded = false,
}) {
    const { notify } = useNotifications();
    const [budget, setBudget] = useState(null);
    const [saving, setSaving] = useState(false);
    const [msg, setMsg] = useState('');

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${apiBase}/api/settings/budget`);
            setBudget(await r.json());
        } catch { /* ignore */ }
    }, [apiBase]);

    useEffect(() => { load(); }, [load]);

    const save = async () => {
        if (!budget) return;
        setSaving(true);
        setMsg('');
        try {
            const r = await fetch(`${apiBase}/api/settings/budget`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(budget),
            });
            const d = await r.json();
            if (d.error) setMsg(`Error: ${d.error}`);
            else {
                setMsg('');
                notify('Budget settings saved', 'success');
            }
        } catch (e) {
            setMsg(`Error: ${e.message}`);
        } finally {
            setSaving(false);
        }
    };

    if (!budget) return <p className="et-ms-loading">Loading budget settings…</p>;

    const field = (label, key, type, opts = {}) => (
        <label className="et-ms-budget-field">
            <span className="et-ms-budget-label">{label}</span>
            {type === 'checkbox' ? (
                <input
                    type="checkbox"
                    checked={!!budget[key]}
                    onChange={(e) => setBudget((b) => ({ ...b, [key]: e.target.checked }))}
                />
            ) : (
                <input
                    className="et-ms-input et-ms-input--narrow"
                    type="number"
                    value={budget[key] ?? ''}
                    min={opts.min ?? 0}
                    max={opts.max}
                    step={opts.step ?? 1}
                    onChange={(e) => {
                        const v = type === 'float'
                            ? parseFloat(e.target.value)
                            : parseInt(e.target.value, 10);
                        setBudget((b) => ({ ...b, [key]: isNaN(v) ? 0 : v }));
                    }}
                />
            )}
            {opts.unit && <span className="et-ms-budget-unit">{opts.unit}</span>}
        </label>
    );

    const fields = (
        <>
            {field('History window', 'history_turns', 'int', { min: 1, max: 40, unit: 'turns' })}
            {field('RAG memory cap', 'rag_max_tokens', 'int', { min: 0, max: 4000, unit: 'tokens' })}
            {field('RAG min relevance', 'rag_min_score', 'float', { min: 0, max: 1, step: 0.05 })}
            {field('Prompt total cap', 'prompt_total_max_chars', 'int', { min: 4000, max: 80000, unit: 'chars' })}
            {field('Dialogue share', 'waterfall_dialogue_chars', 'int', { min: 0, max: 8000, unit: 'chars' })}
            {field('Recent history share', 'waterfall_tier1_history_chars', 'int', { min: 0, max: 40000, unit: 'chars' })}
            {field('Episodic snippet cap', 'episodic_snippet_max_chars', 'int', { min: 220, max: 4000, unit: 'chars' })}
            {field('Technique share', 'waterfall_technique_share', 'float', { min: 0, max: 1, step: 0.05 })}
            {field('Lore share', 'waterfall_nce_share', 'float', { min: 0, max: 1, step: 0.05 })}
            {field('Memory share', 'waterfall_memory_share', 'float', { min: 0, max: 1, step: 0.05 })}
            {field('Max active entities', 'max_active_entities', 'int', { min: 1, max: 20 })}
            {field('Inject all memos', 'inject_inactive_memos', 'checkbox')}
            <div className="et-ms-editor-actions">
                <PrimaryButton onClick={save} disabled={saving}>
                    {saving ? 'Saving…' : 'Save budget'}
                </PrimaryButton>
                {msg && <span className="et-ms-msg">{msg}</span>}
            </div>
        </>
    );

    if (embedded) {
        return (
            <div className="et-ms-budget et-ms-budget--embedded">
                {fields}
            </div>
        );
    }

    return (
        <div className="et-ms-budget">
            <h3 className="et-ms-section-title">Token budget</h3>
            {fields}
        </div>
    );
}

function EmbeddingSection({ apiBase, providerKeyStatus, hideTitle = false }) {
    const { notify } = useNotifications();
    const [settings, setSettings] = useState(null);
    const [saving, setSaving] = useState(false);
    const [msg, setMsg] = useState('');
    const [health, setHealth] = useState(null);
    const [probing, setProbing] = useState(false);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${apiBase}/api/settings/embedding`);
            if (!r.ok) throw new Error('Failed to load embedding settings');
            setSettings(await r.json());
        } catch {
            setSettings({
                embedding_provider: 'auto',
                embedding_model: '',
                embedding_dimensions: 768,
            });
        }
    }, [apiBase]);

    const loadHealth = useCallback(async (deep = false) => {
        try {
            const r = await fetch(`${apiBase}/api/settings/embedding/health${deep ? '?deep=1' : ''}`);
            if (!r.ok) throw new Error('Health check failed');
            setHealth(await r.json());
        } catch {
            setHealth({ available: false, probe_ok: false, message: 'Health check failed.' });
        }
    }, [apiBase]);

    useEffect(() => { load(); }, [load]);
    useEffect(() => { if (settings) loadHealth(false); }, [settings, loadHealth]);

    const runDeepProbe = async () => {
        setProbing(true);
        await loadHealth(true);
        setProbing(false);
    };

    const save = async () => {
        setSaving(true);
        setMsg('');
        try {
            const r = await fetch(`${apiBase}/api/settings/embedding`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(settings),
            });
            const d = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(d.error || 'Save failed');
            setMsg('');
            notify('Embedding settings saved', 'success');
            await load();
            await loadHealth(false);
        } catch (e) {
            setMsg(e.message || 'Save failed');
        } finally {
            setSaving(false);
        }
    };

    if (!settings) return <p className="et-ms-loading">Loading embedding settings…</p>;

    const provider = settings.embedding_provider || 'auto';
    const providerStatus = provider === 'auto'
        ? null
        : providerKeyStatus?.[provider];
    const modelPlaceholder = EMBEDDING_MODEL_DEFAULTS[provider] || 'default model';
    const summary = embeddingHealthSummary(health);

    return (
        <div className="et-ms-budget">
            {!hideTitle ? <h3 className="et-ms-section-title">Embeddings</h3> : null}
            <label className="et-ms-budget-field">
                <span className="et-ms-budget-label">Provider</span>
                <CustomSelect
                    className="et-ms-provider-select"
                    value={provider}
                    onChange={(next) => {
                        setSettings((s) => ({
                            ...s,
                            embedding_provider: next,
                            embedding_model: next === 'auto' ? '' : (s.embedding_model || EMBEDDING_MODEL_DEFAULTS[next] || ''),
                        }));
                    }}
                    options={EMBEDDING_PROVIDERS.map((p) => ({ value: p.id, label: p.label }))}
                />
            </label>
            <label className="et-ms-budget-field">
                <span className="et-ms-budget-label">Model</span>
                <input
                    className="et-ms-input et-ms-input--model"
                    type="text"
                    value={settings.embedding_model || ''}
                    placeholder={modelPlaceholder}
                    onChange={(e) => setSettings((s) => ({ ...s, embedding_model: e.target.value }))}
                />
            </label>
            {providerStatus && providerStatus.state !== 'ok' ? (
                <p className="et-ms-keys-hint et-ms-keys-hint--warn">
                    {providerStatus.detail}
                </p>
            ) : null}
            {summary ? (
                <div className="et-ms-embedding-status" role="status">
                    {health?.deep ? (
                        <span className={`et-ms-health-pill ${health.probe_ok ? 'ok' : 'warn'}`}>
                            {health.probe_ok ? 'Reachable' : 'Unreachable'}
                        </span>
                    ) : null}
                    {summary.available ? (
                        <p className="et-ms-embedding-status__line">
                            Active model {summary.model}
                            {summary.dims ? ` (${summary.dims}d)` : ''}
                            {health?.vec_indexable === false
                                ? ` · sqlite-vec index stays ${health.vec_index_dimensions || 768}d`
                                : ''}
                        </p>
                    ) : (
                        <p className="et-ms-embedding-status__line">
                            {health?.message || 'No provider configured.'}
                        </p>
                    )}
                    {health?.message && (health.deep || !health.available) && summary.available ? (
                        <p className="et-ms-keys-hint et-ms-keys-hint--warn">{health.message}</p>
                    ) : null}
                </div>
            ) : null}
            <div className="et-ms-editor-actions">
                <PrimaryButton onClick={save} disabled={saving}>
                    {saving ? 'Saving…' : 'Save embeddings'}
                </PrimaryButton>
                <GhostButton type="button" onClick={runDeepProbe} disabled={probing}>
                    {probing ? 'Testing…' : 'Test embedding'}
                </GhostButton>
                {msg && <span className="et-ms-msg">{msg}</span>}
            </div>
        </div>
    );
}

function turnEstimate(taskSource, localMode) {
    if (localMode) return 'local';
    let total = 0;
    for (const task of VISIBLE_TASKS) {
        const primary = taskSource?.[task]?.assignments?.[0];
        if (!primary || assignmentIsLocal(primary, localMode)) continue;
        total += taskCost(task, primary);
    }
    return `${fmt$(total)} per turn`;
}

function MsCollapsiblePanel({
    title,
    actions = null,
    className = '',
    defaultOpen = true,
    tourKey = null,
    children,
}) {
    const [open, setOpen] = useState(defaultOpen);

    return (
        <section
            className={`et-ms-panel et-ms-panel--collapsible ${open ? 'is-open' : 'is-collapsed'} ${className}`.trim()}
            {...(tourKey ? { 'data-et-tour': tourKey } : {})}
        >
            <div className="et-ms-panel__head">
                <button
                    type="button"
                    className="et-ms-panel__toggle"
                    onClick={() => setOpen((v) => !v)}
                    aria-expanded={open}
                >
                    <Icons.ChevronRight
                        className={`et-select-arrow et-ms-panel__chevron ${open ? 'et-select-arrow--open' : ''}`}
                        aria-hidden
                    />
                    <span className="et-ms-section-title et-ms-panel__title">{title}</span>
                </button>
                {actions ? (
                    <div className="et-ms-section-actions" onClick={(e) => e.stopPropagation()}>
                        {actions}
                    </div>
                ) : null}
            </div>
            {open ? <div className="et-ms-panel__body">{children}</div> : null}
        </section>
    );
}

const SETTINGS_TABS = [
    { id: 'models', label: 'Models' },
    { id: 'look', label: 'Look' },
    { id: 'writing', label: 'Writing' },
    { id: 'prompts', label: 'Tuning' },
    { id: 'backups', label: 'Backups' },
    { id: 'phone', label: 'Phone' },
];

function initialSettingsTab() {
    try {
        const saved = sessionStorage.getItem('et-settings-tab');
        if (SETTINGS_TABS.some((tab) => tab.id === saved)) return saved;
    } catch {
        /* ignore */
    }
    return 'models';
}

export default function ModelSettings({
    apiBase,
    onResetSetup = null,
}) {
    const base = (apiBase || '').replace(/\/$/, '');
    const [config, setConfig] = useState(null);
    const [keysSnapshot, setKeysSnapshot] = useState(null);
    const [providerTests, setProviderTests] = useState({});
    const [freeTierMsg, setFreeTierMsg] = useState('');
    const [switchingLocal, setSwitchingLocal] = useState(false);
    const [applyingFree, setApplyingFree] = useState(false);
    const [promptGuideOpen, setPromptGuideOpen] = useState(false);
    const [settingsTab, setSettingsTab] = useState(initialSettingsTab);
    const { catalogs, loading: catalogLoading, fetchCatalog } = useProviderModelCatalog(base);

    const handleTestResult = useCallback((provider, result) => {
        setProviderTests((prev) => ({ ...prev, [provider]: result }));
    }, []);

    const providerKeyStatus = providerStatusFromKeys(keysSnapshot, providerTests);
    const localMode = config?.routing_mode === 'local';

    const refreshAllCatalogs = useCallback(() => {
        for (const p of ALLOWED_PROVIDERS) {
            void fetchCatalog(p, { refresh: true });
        }
    }, [fetchCatalog]);

    const selectSettingsTab = useCallback((next) => {
        if (!SETTINGS_TABS.some((tab) => tab.id === next)) return;
        setSettingsTab(next);
        try {
            sessionStorage.setItem('et-settings-tab', next);
        } catch {
            /* ignore */
        }
    }, []);

    useEffect(() => {
        const onTab = (event) => {
            selectSettingsTab(event.detail);
        };
        window.addEventListener('et-settings-tab', onTab);
        return () => window.removeEventListener('et-settings-tab', onTab);
    }, [selectSettingsTab]);

    const loadConfig = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/settings/models`);
            const data = await r.json();
            setConfig(data);
        } catch { /* ignore */ }
    }, [base]);

    useEffect(() => {
        if (!config || !fetchCatalog) return;
        for (const p of ALLOWED_PROVIDERS) {
            void fetchCatalog(p);
        }
    }, [config, fetchCatalog]);

    useEffect(() => { loadConfig(); }, [loadConfig]);

    const toggleLocalMode = async () => {
        setSwitchingLocal(true);
        setFreeTierMsg('');
        const next = localMode ? 'cloud' : 'local';
        try {
            const r = await fetch(`${base}/api/settings/models/routing-mode`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ mode: next }),
            });
            const d = await r.json();
            if (!r.ok) throw new Error(d.error || 'Could not switch routing mode');
            await loadConfig();
        } catch (e) {
            setFreeTierMsg(e.message || 'Could not switch routing mode');
        } finally {
            setSwitchingLocal(false);
        }
    };

    const applyFreeTier = async () => {
        setApplyingFree(true);
        setFreeTierMsg('');
        try {
            const r = await fetch(`${base}/api/settings/models/apply-free-tier`, { method: 'POST' });
            const d = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(d.error || 'Could not apply cheaper models');
            setFreeTierMsg('Using cheaper/free models. Configured keys stay first.');
            await loadConfig();
        } catch (e) {
            setFreeTierMsg(e.message || 'Could not apply cheaper models');
        } finally {
            setApplyingFree(false);
        }
    };

    if (!config) return <p className="et-ms-loading">Loading model settings…</p>;

    const taskSource = routingTaskSource(config);

    return (
        <div className={`et-ms-root${settingsTab === 'prompts' ? ' et-ms-root--prompts' : ''}`}>
            <div className="et-ms-tabbar">
                <div className="et-settings-tabs" role="tablist" aria-label="Settings">
                    {SETTINGS_TABS.map((tab) => (
                        <button
                            key={tab.id}
                            type="button"
                            role="tab"
                            aria-selected={settingsTab === tab.id}
                            className={`et-settings-tab et-btn${settingsTab === tab.id ? ' active' : ''}`}
                            onClick={() => selectSettingsTab(tab.id)}
                        >
                            {tab.label}
                        </button>
                    ))}
                </div>
            </div>

            {settingsTab === 'look' ? (
                <div data-et-tour="settings-look"><LookFields /></div>
            ) : null}

            {settingsTab === 'phone' ? <PhoneAccess apiBase={base} /> : null}

            {settingsTab === 'backups' ? <BackupsPanel apiBase={base} /> : null}

            {settingsTab === 'writing' ? (
                <div data-et-tour="settings-prose-markers">
                    <ProseMarkersFields />
                </div>
            ) : null}

            {settingsTab === 'prompts' ? (
                <div className="et-ms-tabpanel--prompts">
                    <PromptLibraryFields
                        apiBase={base}
                        onGuide={() => setPromptGuideOpen(true)}
                    />
                </div>
            ) : null}

            <PromptGuidePanel open={promptGuideOpen} onClose={() => setPromptGuideOpen(false)} />

            {settingsTab === 'models' ? (
            <div className="et-ms-models">
            <section data-et-tour="settings-keys">
                <h3 className="et-ms-subsection-title">API keys</h3>
                <ApiKeysSection
                    apiBase={base}
                    onKeysChanged={setKeysSnapshot}
                    onTestResult={handleTestResult}
                    hideTitle
                />
            </section>

            <section data-et-tour="settings-assign">
                <div className="et-ms-jobs-head">
                    <div className="et-ms-jobs-title">
                        <h3 className="et-ms-subsection-title">Jobs</h3>
                        <span className="et-ms-cost-note">{turnEstimate(taskSource, localMode)}</span>
                    </div>
                    <div className="et-ms-section-actions">
                        <GhostButton
                            type="button"
                            onClick={toggleLocalMode}
                            disabled={switchingLocal || applyingFree}
                            aria-pressed={localMode}
                            title="Ollama only"
                        >
                            {switchingLocal ? 'Switching…' : (localMode ? 'Local mode on' : 'Local mode')}
                        </GhostButton>
                        <GhostButton
                            type="button"
                            disabled={applyingFree || switchingLocal || localMode}
                            onClick={() => applyFreeTier()}
                        >
                            {applyingFree ? 'Applying…' : 'Cheaper models'}
                        </GhostButton>
                        <GhostButton type="button" onClick={refreshAllCatalogs}>
                            Refresh lists
                        </GhostButton>
                    </div>
                </div>
                {freeTierMsg ? <p className="et-ms-cost-note">{freeTierMsg}</p> : null}
                {VISIBLE_TASKS.filter((t) => taskSource[t]).map((task) => (
                    <TaskRow
                        key={task}
                        task={task}
                        chain={taskSource[task]}
                        config={config}
                        apiBase={base}
                        providerKeyStatus={providerKeyStatus}
                        localMode={localMode}
                        catalogs={catalogs}
                        fetchCatalog={fetchCatalog}
                        catalogLoading={catalogLoading}
                        onSaved={loadConfig}
                        onReset={loadConfig}
                    />
                ))}
            </section>

            <MsCollapsiblePanel title="Embeddings" defaultOpen={false} tourKey="settings-assign">
                <EmbeddingSection
                    apiBase={base}
                    providerKeyStatus={providerKeyStatus}
                    hideTitle
                />
            </MsCollapsiblePanel>
            <MsCollapsiblePanel title="Context" defaultOpen={false} tourKey="settings-assign">
                <BudgetSection apiBase={base} embedded />
                {typeof onResetSetup === 'function' ? (
                    <div className="et-ms-section-actions">
                        <GhostButton type="button" onClick={() => onResetSetup({ clearKeys: false })}>
                            Show Setup again
                        </GhostButton>
                        <GhostButton type="button" onClick={() => onResetSetup({ clearKeys: true })}>
                            Clear keys and Setup
                        </GhostButton>
                    </div>
                ) : null}
            </MsCollapsiblePanel>
            </div>
            ) : null}
        </div>
    );
}
