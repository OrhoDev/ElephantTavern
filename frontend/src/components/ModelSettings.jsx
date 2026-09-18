import { useCallback, useEffect, useState } from 'react';
import CustomSelect from './ui/CustomSelect';
import GhostButton from './ui/GhostButton';
import PrimaryButton from './ui/PrimaryButton';
import TruncText from './ui/TruncText';
import { Icons } from './ui/Icons';
import ProseMarkersFields from './play/ProseMarkersFields';
import { useNotifications } from '../context/NotificationContext';
import {
    providerOptions,
} from '../utils/modelGuide';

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
    'openrouter:meta-llama/llama-3.3-70b-instruct:free': [0, 0],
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
};

const VISIBLE_TASKS = ['narrator', 'intent', 'referee', 'classifier', 'analyst', 'architect'];

const TASK_LABELS = {
    narrator: 'Narrator',
    intent: 'Intent (NPC)',
    referee: 'Referee',
    classifier: 'Classifier',
    analyst: 'Analyst',
    architect: 'Generate with AI',
};

const ALLOWED_PROVIDERS = [
    'cerebras', 'groq', 'sambanova', 'openrouter', 'mistral', 'github_models', 'cohere',
    'gemini', 'ollama', 'anthropic', 'openai',
];
const CUSTOM_MODEL_VALUE = '__custom__';
const PROVIDER_MODELS = {
    cerebras: ['gpt-oss-120b'],
    sambanova: ['Meta-Llama-3.3-70B-Instruct', 'DeepSeek-V3.1'],
    openrouter: [
        'meta-llama/llama-3.3-70b-instruct:free',
        'meta-llama/llama-3.1-8b-instruct:free',
    ],
    mistral: ['mistral-small-latest'],
    github_models: ['openai/gpt-4o-mini'],
    cohere: ['command-a-plus-05-2026'],
    ollama: [
        'llama3.2:3b',
        'llama3.1:8b',
        'nomic-embed-text',
    ],
    groq: [
        'qwen/qwen3.6-27b',
        'openai/gpt-oss-20b',
        'openai/gpt-oss-120b',
    ],
    anthropic: [
        'claude-haiku-4-5-20251001',
        'claude-sonnet-4-6',
    ],
    openai: [
        'gpt-4o-mini',
        'gpt-4o',
    ],
    gemini: [
        'gemini-3.6-flash',
        'gemini-3.5-flash',
        'gemini-3.5-flash-lite',
        'gemini-3.1-flash-lite',
        'gemini-3.1-flash-lite-preview',
        'gemini-3.1-pro-preview',
        'gemini-3-flash-preview',
        'gemini-3-pro-preview',
        'gemini-2.5-flash',
        'gemini-2.5-flash-lite',
        'gemini-2.5-pro',
    ],
};

function defaultModelForProvider(provider) {
    const list = PROVIDER_MODELS[provider] || [];
    return list[0] || '';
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
    { id: 'ollama', label: 'Ollama' },
    { id: 'openai', label: 'OpenAI' },
    { id: 'gemini', label: 'Gemini' },
];

const EMBEDDING_MODEL_DEFAULTS = {
    auto: '',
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

function estimateCost(assignment) {
    const key = modelKey(assignment.provider, assignment.model);
    const [ip, op] = PRICE_PER_1K[key] || [0, 0];
    return { ip, op };
}

function taskCost(task, assignment) {
    const tokens = TASK_TOKENS[task] || { input: 0, output: 0 };
    const { ip, op } = estimateCost(assignment);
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

function assignmentCostLabel(task, assignment, localMode) {
    if (assignmentIsLocal(assignment, localMode)) return { kind: 'local', text: 'local' };
    const cost = taskCost(task, assignment);
    if (cost === 0) return { kind: 'free', text: '$0' };
    return { kind: 'paid', text: fmt$(cost) };
}

function routingTaskSource(config) {
    if (config?.routing_mode === 'local' && config.live && typeof config.live === 'object') {
        return config.live;
    }
    return config || {};
}

function AssignmentRow({ a, idx, onChange, onRemove, canRemove }) {
    const provider = String(a.provider || 'ollama');
    const presets = PROVIDER_MODELS[provider] || [];
    const model = String(a.model || '');
    const isCustomModel = model !== '' && !presets.includes(model);
    const modelSelectValue = isCustomModel ? CUSTOM_MODEL_VALUE : (model || defaultModelForProvider(provider));
    const modelOptions = [
        ...presets.map((m) => ({
            value: m,
            label: m,
        })),
        { value: CUSTOM_MODEL_VALUE, label: 'Custom…' },
    ];
    return (
        <div className="et-ms-assign-row">
            <span className="et-ms-assign-rank">{idx === 0 ? 'Primary' : `Fallback ${idx}`}</span>
            <CustomSelect
                className="et-ms-provider-select"
                value={provider}
                listMinWidth="14rem"
                listClassName="et-combobox__list--ms-provider"
                onChange={(nextProvider) => {
                    onChange({
                        ...a,
                        provider: nextProvider,
                        model: defaultModelForProvider(nextProvider),
                    });
                }}
                options={providerOptions()}
            />
            <div className="et-ms-model-cell">
                <CustomSelect
                    className="et-ms-model-select"
                    value={modelSelectValue}
                    upwards
                    listMinWidth="18rem"
                    listClassName="et-combobox__list--ms-model"
                    onChange={(next) => {
                        if (next === CUSTOM_MODEL_VALUE) {
                            onChange({ ...a, model: '' });
                            return;
                        }
                        onChange({ ...a, model: next });
                    }}
                    options={modelOptions}
                />
                {(modelSelectValue === CUSTOM_MODEL_VALUE || !model) ? (
                    <input
                        className="et-ms-input et-ms-input--model"
                        value={model}
                        onChange={(e) => onChange({ ...a, model: e.target.value })}
                        placeholder="Type exact model id"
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
                title="Max output tokens"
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
            />
            {canRemove && (
                <GhostButton
                    className="et-ms-remove-btn"
                    onClick={onRemove}
                    title="Remove fallback"
                >
                    ✕
                </GhostButton>
            )}
        </div>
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
    'GITHUB_MODELS_TOKEN',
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
        await fetch(`${apiBase}/api/keys/${keyName}`, { method: 'DELETE' });
        setConfirmClear(null);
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
                    const isUrl = keyName === 'OLLAMA_BASE_URL';
                    const isEditing = editing === keyName;
                    const isConfirming = confirmClear === keyName;
                    const flash = testFlash[provider];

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
                                        placeholder={isUrl ? 'http://localhost:11434' : 'Paste API key…'}
                                        autoFocus
                                    />
                                ) : (
                                    <button
                                        type="button"
                                        className="et-ms-keys-preview-btn"
                                        onClick={() => {
                                            setEditing(keyName);
                                            setDraft(isUrl ? (row.preview || 'http://localhost:11434') : '');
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
                                        <GhostButton
                                            className="et-ms-keys-action"
                                            onClick={() => runTest(provider)}
                                            disabled={testing[provider] || testingAll}
                                        >
                                            {testing[provider] ? '…' : 'Test'}
                                        </GhostButton>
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
                                                onClick={() => { setEditing(keyName); setDraft(isUrl ? (row.preview || 'http://localhost:11434') : ''); }}
                                            >
                                                Set
                                            </GhostButton>
                                        ) : null}
                                    </>
                                )}
                            </span>
                            <span className={`et-ms-keys-status et-ms-keys-status--${flash?.kind || (row.set || isUrl ? 'idle' : 'muted')}`}>
                                {flash?.text || (row.set || isUrl ? '○ Ready' : '○ Not set')}
                            </span>
                        </div>
                    );
                })}
            </div>
            <div className="et-ms-editor-actions">
                <GhostButton onClick={runTestAll} disabled={testingAll}>
                    {testingAll ? 'Testing all…' : 'Test all providers'}
                </GhostButton>
            </div>
        </div>
    );
}

function TaskRow({ task, chain, onSaved, onReset, apiBase, providerKeyStatus, localMode = false }) {
    const { notify } = useNotifications();
    const [expanded, setExpanded] = useState(false);
    const [assignments, setAssignments] = useState(chain.assignments);
    const [saving, setSaving] = useState(false);
    const [msg, setMsg] = useState('');

    const primary = assignments[0] || {};
    const fallbacks = assignments.slice(1);
    const costLabel = assignmentCostLabel(task, primary, localMode);
    const provKey = primary.provider === 'ollama' ? 'ollama' : (primary.provider || '');
    const providerHealth = providerKeyStatus?.[provKey] || { state: 'untested', detail: undefined };
    const keyStatus = providerHealth.state;
    const providerTip = providerHealth.detail;
    const showHealth =
        keyStatus === 'missing' || keyStatus === 'warn' || keyStatus === 'fail';
    const fallbackLabel = fallbacks.length
        ? fallbacks.map((f) => f.model || '?').join(' → ')
        : '';
    const fallbackSummary = fallbacks.length === 0
        ? '—'
        : fallbacks.length === 1
            ? `1 fallback`
            : `${fallbacks.length} fallbacks`;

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

    return (
        <div className={`et-ms-task-row ${expanded ? 'et-ms-task-row--open' : ''}`}>
            <button
                className="et-ms-task-head"
                type="button"
                onClick={() => setExpanded((v) => !v)}
                aria-expanded={expanded}
            >
                <Icons.ChevronRight
                    className={`et-select-arrow et-ms-task-arrow ${expanded ? 'et-select-arrow--open' : ''}`}
                    aria-hidden
                />
                <span className="et-ms-task-label">
                    {TASK_LABELS[task] || task}
                </span>
                <span className="et-ms-task-model">
                    {showHealth ? (
                        <span className="et-ms-provider-warn" title={providerTip || undefined} aria-hidden>
                            {keyStatus === 'fail' ? '✕' : '⚠'}
                        </span>
                    ) : null}
                    <TruncText className="et-ms-task-model__name">{primary.model || '—'}</TruncText>
                </span>
                <TruncText
                    className="et-ms-task-fallbacks"
                    titleText={fallbackLabel || undefined}
                >
                    {fallbackSummary}
                </TruncText>
                <span className="et-ms-task-cost">
                    {costLabel.kind === 'local' ? (
                        <span className="et-ms-free">local</span>
                    ) : costLabel.kind === 'free' ? (
                        <span className="et-ms-free">$0</span>
                    ) : (
                        costLabel.text
                    )}
                </span>
            </button>

            {expanded && (
                <div className="et-ms-task-editor">
                    {localMode ? (
                        <p className="et-ms-cost-note">
                            Local mode overlays Ollama at runtime. Turn it off to edit stored cloud chains.
                        </p>
                    ) : null}
                    {assignments.map((a, i) => (
                        <AssignmentRow
                            key={i}
                            a={a}
                            idx={i}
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
                                    { provider: 'gemini', model: 'gemini-3.5-flash', max_tokens: 512, temperature: 0.1 },
                                ])
                            }
                        >
                            + Add fallback
                        </GhostButton>
                        <GhostButton onClick={reset} disabled={saving || localMode}>Reset default</GhostButton>
                        <PrimaryButton onClick={save} disabled={saving || localMode}>
                            {saving ? 'Saving…' : 'Save'}
                        </PrimaryButton>
                        {msg && <span className="et-ms-msg">{msg}</span>}
                    </div>
                </div>
            )}
        </div>
    );
}

function BudgetSection({
    apiBase,
    embedded = false,
    tokenEconomyPreset,
    setTokenEconomyPreset,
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
            {typeof setTokenEconomyPreset === 'function' ? (
                <label className="et-ms-budget-field">
                    <span className="et-ms-budget-label">Economy preset</span>
                    <CustomSelect
                        className="et-ms-provider-select"
                        value={tokenEconomyPreset || 'off'}
                        onChange={setTokenEconomyPreset}
                        options={[
                            { label: 'Off (default play)', value: 'off' },
                            { label: 'Moderate (free API)', value: 'moderate' },
                            { label: 'Aggressive (Groq TPM)', value: 'aggressive' },
                        ]}
                    />
                </label>
            ) : null}
            {field('History window', 'history_turns', 'int', { min: 1, max: 40, unit: 'turns' })}
            {field('RAG memory cap', 'rag_max_tokens', 'int', { min: 0, max: 4000, unit: 'tokens' })}
            {field('RAG min relevance', 'rag_min_score', 'float', { min: 0, max: 1, step: 0.05 })}
            {field('Prompt total cap', 'prompt_total_max_chars', 'int', { min: 4000, max: 80000, unit: 'chars' })}
            {field('Dialogue share', 'waterfall_dialogue_chars', 'int', { min: 0, max: 8000, unit: 'chars' })}
            {field('Recent history share', 'waterfall_tier1_history_chars', 'int', { min: 0, max: 12000, unit: 'chars' })}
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
                <h4 className="et-ms-subsection-title">Token budget</h4>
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

function CostSummary({ config, embedded = false, localMode = false }) {
    const rows = VISIBLE_TASKS
        .map((task) => {
            const chain = config[task];
            if (!chain) return null;
            const primary = chain.assignments[0];
            const label = assignmentCostLabel(task, primary, localMode);
            const numeric = assignmentIsLocal(primary, localMode) ? 0 : taskCost(task, primary);
            return { task, label, numeric };
        })
        .filter(Boolean);

    const total = rows.reduce((s, r) => s + r.numeric, 0);

    const body = (
        <>
            {embedded ? <h4 className="et-ms-subsection-title">Estimated cost per turn</h4> : null}
            <table className="et-ms-cost-table">
                <tbody>
                    {rows.map(({ task, label }) => (
                        <tr key={task}>
                            <td className="et-ms-cost-task">{TASK_LABELS[task]}</td>
                            <td className="et-ms-cost-val">
                                {label.kind !== 'paid' ? (
                                    <span className="et-ms-free">{label.text}</span>
                                ) : (
                                    label.text
                                )}
                            </td>
                        </tr>
                    ))}
                    <tr className="et-ms-cost-total">
                        <td>Total per turn</td>
                        <td className="et-ms-cost-val">{localMode ? <span className="et-ms-free">local</span> : fmt$(total)}</td>
                    </tr>
                    <tr className="et-ms-cost-total">
                        <td>Per 100 turns</td>
                        <td className="et-ms-cost-val">{localMode ? <span className="et-ms-free">local</span> : fmt$(total * 100)}</td>
                    </tr>
                </tbody>
            </table>
        </>
    );

    if (embedded) {
        return <div className="et-ms-cost et-ms-cost--embedded">{body}</div>;
    }

    return (
        <div className="et-ms-cost">
            <h3 className="et-ms-section-title">Estimated cost per turn</h3>
            {body}
        </div>
    );
}

function ContentSafetySection({ apiBase, hideTitle = false }) {
    const { notify } = useNotifications();
    const [threshold, setThreshold] = useState('none');
    const [loaded, setLoaded] = useState(false);
    const [saving, setSaving] = useState(false);

    const load = useCallback(async () => {
        try {
            const r = await fetch(`${apiBase}/api/settings/gemini-safety`);
            if (!r.ok) throw new Error('Failed to load');
            const d = await r.json();
            setThreshold(d.threshold === 'high' ? 'high' : 'none');
        } catch {
            setThreshold('none');
        } finally {
            setLoaded(true);
        }
    }, [apiBase]);

    useEffect(() => { load(); }, [load]);

    const save = async (next) => {
        setSaving(true);
        try {
            const r = await fetch(`${apiBase}/api/settings/gemini-safety`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ threshold: next }),
            });
            const d = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(d.error || 'Save failed');
            setThreshold(d.threshold === 'high' ? 'high' : 'none');
            notify('Gemini safety setting saved', 'success');
        } catch (e) {
            notify(e.message || 'Save failed', 'error');
        } finally {
            setSaving(false);
        }
    };

    if (!loaded) return <p className="et-ms-loading">Loading content settings…</p>;

    return (
        <div className="et-ms-budget">
            {!hideTitle ? <h3 className="et-ms-section-title">Content</h3> : null}
            <label className="et-ms-budget-field">
                <span className="et-ms-budget-label">Gemini safety</span>
                <CustomSelect
                    className="et-ms-provider-select"
                    value={threshold}
                    disabled={saving}
                    onChange={(next) => {
                        const v = next === 'high' ? 'high' : 'none';
                        setThreshold(v);
                        void save(v);
                    }}
                    options={[
                        { value: 'none', label: 'Least restrictive' },
                        { value: 'high', label: 'Block high-risk' },
                    ]}
                />
            </label>
        </div>
    );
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

export default function ModelSettings({
    apiBase,
    tokenEconomyPreset,
    setTokenEconomyPreset,
}) {
    const base = (apiBase || '').replace(/\/$/, '');
    const [config, setConfig] = useState(null);
    const [keysSnapshot, setKeysSnapshot] = useState(null);
    const [providerTests, setProviderTests] = useState({});
    const [applyingFreeTier, setApplyingFreeTier] = useState(false);
    const [freeTierMsg, setFreeTierMsg] = useState('');
    const [switchingLocal, setSwitchingLocal] = useState(false);

    const handleTestResult = useCallback((provider, result) => {
        setProviderTests((prev) => ({ ...prev, [provider]: result }));
    }, []);

    const providerKeyStatus = providerStatusFromKeys(keysSnapshot, providerTests);
    const localMode = config?.routing_mode === 'local';

    const loadConfig = useCallback(async () => {
        try {
            const r = await fetch(`${base}/api/settings/models`);
            setConfig(await r.json());
        } catch { /* ignore */ }
    }, [base]);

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
        setApplyingFreeTier(true);
        setFreeTierMsg('');
        try {
            const r = await fetch(`${base}/api/settings/models/apply-free-tier`, { method: 'POST' });
            const d = await r.json();
            if (!r.ok) throw new Error(d.error || 'Apply failed');
            setFreeTierMsg('Free-tier routing applied to all tasks.');
            await loadConfig();
        } catch (e) {
            setFreeTierMsg(e.message || 'Apply failed');
        } finally {
            setApplyingFreeTier(false);
        }
    };

    if (!config) return <p className="et-ms-loading">Loading model settings…</p>;

    const taskSource = routingTaskSource(config);

    return (
        <div className="et-ms-root">
            <MsCollapsiblePanel title="Writing style" tourKey="settings-prose-markers" defaultOpen>
                <ProseMarkersFields />
            </MsCollapsiblePanel>

            <MsCollapsiblePanel title="API keys" tourKey="settings-keys">
                <ApiKeysSection
                    apiBase={base}
                    onKeysChanged={setKeysSnapshot}
                    onTestResult={handleTestResult}
                    hideTitle
                />
                <ContentSafetySection apiBase={base} hideTitle />
            </MsCollapsiblePanel>

            <MsCollapsiblePanel
                title="Model assignments"
                tourKey="settings-assign"
                actions={(
                    <>
                    <GhostButton
                        onClick={toggleLocalMode}
                        disabled={switchingLocal}
                        aria-pressed={localMode}
                        title="Ollama only"
                    >
                        {switchingLocal ? 'Switching…' : (localMode ? 'Local mode on' : 'Local mode')}
                    </GhostButton>
                    <GhostButton
                        onClick={applyFreeTier}
                        disabled={applyingFreeTier || localMode}
                        title="Apply free-tier provider order"
                    >
                        {applyingFreeTier ? 'Applying…' : 'Apply free-tier preset'}
                    </GhostButton>
                    </>
                )}
            >
                {freeTierMsg ? <p className="et-ms-cost-note">{freeTierMsg}</p> : null}
                {localMode ? (
                    <p className="et-ms-cost-note">
                        Showing live Ollama overlay. Stored cloud chains are unchanged until you turn local mode off.
                    </p>
                ) : null}
                <div className="et-ms-table-header">
                    <span aria-hidden className="et-ms-table-header__chev" />
                    <span>Task</span>
                    <span>Model</span>
                    <span>Fallbacks</span>
                    <span>Cost</span>
                </div>
                {VISIBLE_TASKS.filter((t) => taskSource[t]).map((task) => (
                    <TaskRow
                        key={task}
                        task={task}
                        chain={taskSource[task]}
                        apiBase={base}
                        providerKeyStatus={providerKeyStatus}
                        localMode={localMode}
                        onSaved={loadConfig}
                        onReset={loadConfig}
                    />
                ))}
            </MsCollapsiblePanel>

            <MsCollapsiblePanel title="Embeddings" defaultOpen={false}>
                <EmbeddingSection
                    apiBase={base}
                    providerKeyStatus={providerKeyStatus}
                    hideTitle
                />
            </MsCollapsiblePanel>

            <MsCollapsiblePanel title="Usage &amp; token budget" className="et-ms-panel--usage" tourKey="settings-usage">
                <div className="et-ms-usage-grid">
                    <CostSummary config={taskSource} embedded localMode={localMode} />
                    <BudgetSection
                        apiBase={base}
                        embedded
                        tokenEconomyPreset={tokenEconomyPreset}
                        setTokenEconomyPreset={setTokenEconomyPreset}
                    />
                </div>
            </MsCollapsiblePanel>
        </div>
    );
}
