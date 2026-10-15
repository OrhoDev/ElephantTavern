import { useCallback, useEffect, useMemo, useState } from 'react';
import CustomSelect from './ui/CustomSelect';
import GhostButton from './ui/GhostButton';
import { providerOptions } from '../utils/modelGuide';
import {
    useProviderModelCatalog,
    modelOptionsFromCatalog,
} from '../hooks/useProviderModelCatalog';
import '../onboarding/setupSheet.css';

const CUSTOM_MODEL_VALUE = '__custom__';

function primaryOf(config, task) {
    const chain = config?.[task] || config?.live?.[task];
    const a = chain?.assignments?.[0];
    if (!a) return { provider: 'openrouter', model: '' };
    return {
        provider: String(a.provider || 'openrouter').toLowerCase(),
        model: String(a.model || ''),
    };
}

function modelsForProvider(config, provider, ollamaTags, task) {
    const p = String(provider || '').toLowerCase();
    const role = task === 'narrator' ? 'story' : 'fast';
    const serverDefault = String(config?.provider_defaults?.[role]?.[p] || '').trim();
    if (p === 'ollama' && ollamaTags.length) {
        return ollamaTags;
    }
    const chain = config?.[task] || config?.live?.[task];
    const out = serverDefault ? [serverDefault] : [];
    for (const a of chain?.assignments || []) {
        if (String(a.provider || '').toLowerCase() !== p) continue;
        const mid = String(a.model || '').trim();
        if (mid && !out.includes(mid)) out.push(mid);
    }
    return out;
}

export default function SimpleModelPickers({
    apiBase,
    compact = false,
    showFreeTier = true,
    onSaved,
}) {
    const base = (apiBase || '').replace(/\/$/, '');
    const [config, setConfig] = useState(null);
    const [ollamaTags, setOllamaTags] = useState([]);
    const [saving, setSaving] = useState('');
    const [msg, setMsg] = useState('');
    const [story, setStory] = useState({ provider: 'openrouter', model: '' });
    const [fast, setFast] = useState({ provider: 'openrouter', model: '' });
    const { catalogs, fetchCatalog } = useProviderModelCatalog(base);

    const load = useCallback(async () => {
        try {
            const [modelsR, localR] = await Promise.all([
                fetch(`${base}/api/settings/models`),
                fetch(`${base}/api/settings/local-backends`).catch(() => null),
            ]);
            const models = modelsR.ok ? await models.json() : null;
            setConfig(models || {});
            if (!models) setMsg('Could not load models from the engine.');
            let tags = [];
            if (localR && localR.ok) {
                const local = await localR.json();
                tags = Array.isArray(local?.ollama?.models) ? local.ollama.models.filter(Boolean) : [];
            }
            setOllamaTags(tags);
            if (models) {
                const s = primaryOf(models, 'narrator');
                const f = primaryOf(models, 'classifier');
                setStory({ provider: s.provider, model: s.model || '' });
                setFast({ provider: f.provider, model: f.model || '' });
                void fetchCatalog(s.provider);
                void fetchCatalog(f.provider);
            }
        } catch {
            setConfig({});
            setMsg('Could not load models from the engine.');
        }
    }, [base, fetchCatalog]);

    useEffect(() => { load(); }, [load]);

    const saveRole = async (role, next) => {
        setSaving(role);
        setMsg('');
        try {
            const r = await fetch(`${base}/api/settings/models/simple`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ role, provider: next.provider, model: next.model }),
            });
            const d = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(d.error || d.detail || 'Could not save model');
            await load();
            onSaved?.();
        } catch (e) {
            setMsg(e.message || 'Could not save model');
        } finally {
            setSaving('');
        }
    };

    const applyFreeTier = async () => {
        setSaving('free');
        setMsg('');
        try {
            const r = await fetch(`${base}/api/settings/models/apply-free-tier`, { method: 'POST' });
            const d = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(d.error || 'Could not apply cheaper models');
            setMsg('Using cheaper/free models. Configured keys stay first.');
            await load();
            onSaved?.();
        } catch (e) {
            setMsg(e.message || 'Could not apply cheaper models');
        } finally {
            setSaving('');
        }
    };

    const providerOpts = useMemo(() => providerOptions(), []);

    const renderPicker = (role, value, setValue, label) => {
        const task = role === 'story' ? 'narrator' : 'classifier';
        const presets = modelsForProvider(config, value.provider, ollamaTags, task);
        const catalog = catalogs?.[String(value.provider || '').toLowerCase()];
        const modelOptions = modelOptionsFromCatalog(
            catalog,
            presets,
            value.model,
            { customValue: CUSTOM_MODEL_VALUE },
        );
        const known = modelOptions.map((o) => o.value).filter((v) => v !== CUSTOM_MODEL_VALUE);
        const modelValue = value.model && known.includes(value.model)
            ? value.model
            : (value.model || presets[0] || '');

        return (
            <label className="et-simple-models__field">
                <span className="et-simple-models__label">{label}</span>
                <div className="et-simple-models__row">
                    <CustomSelect
                        className="et-ms-provider-select"
                        value={value.provider}
                        disabled={Boolean(saving)}
                        onChange={(provider) => {
                            const nextProvider = String(provider || '').toLowerCase();
                            const nextModels = modelsForProvider(config, nextProvider, ollamaTags, task);
                            const next = { provider: nextProvider, model: nextModels[0] || '' };
                            setValue(next);
                            void fetchCatalog(nextProvider);
                            if (next.model) void saveRole(role, next);
                        }}
                        options={providerOpts}
                    />
                    <CustomSelect
                        className="et-ms-provider-select"
                        value={modelValue || CUSTOM_MODEL_VALUE}
                        searchable
                        sortOptions={value.provider !== 'openrouter'}
                        disabled={Boolean(saving) || !modelOptions.length}
                        onChange={(model) => {
                            if (model === CUSTOM_MODEL_VALUE) return;
                            const next = { ...value, model: String(model || '').trim() };
                            setValue(next);
                            if (next.model) void saveRole(role, next);
                        }}
                        options={modelOptions.length ? modelOptions : [{ value: '', label: 'Pick a model in Settings' }]}
                    />
                </div>
            </label>
        );
    };

    if (!config) {
        return <p className="et-ms-loading">Loading models…</p>;
    }

    return (
        <div className={`et-simple-models${compact ? ' et-simple-models--compact' : ''}`}>
            {renderPicker('story', story, setStory, 'Story')}
            {renderPicker('fast', fast, setFast, 'Fast jobs')}
            {showFreeTier ? (
                <GhostButton
                    type="button"
                    disabled={saving === 'free'}
                    onClick={() => applyFreeTier()}
                >
                    {saving === 'free' ? 'Applying…' : 'Use cheaper/free models'}
                </GhostButton>
            ) : null}
            {msg ? <p className="et-simple-models__msg">{msg}</p> : null}
        </div>
    );
}
