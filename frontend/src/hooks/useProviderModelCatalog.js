import { useCallback, useRef, useState } from 'react';

/**
 * Server-fetched model catalogs for settings (localhost catalog API + API keys).
 */
export function useProviderModelCatalog(apiBase) {
    const base = (apiBase || '').replace(/\/$/, '');
    const [catalogs, setCatalogs] = useState({});
    const [loading, setLoading] = useState({});
    const inflight = useRef({});

    const fetchCatalog = useCallback(
        async (provider, { refresh = false } = {}) => {
            const p = String(provider || '').trim().toLowerCase();
            if (!p || !base) return null;
            if (inflight.current[p] && !refresh) {
                return inflight.current[p];
            }
            setLoading((prev) => ({ ...prev, [p]: true }));
            const promise = (async () => {
                try {
                    const q = new URLSearchParams({ provider: p, refresh: refresh ? '1' : '0' });
                    const r = await fetch(`${base}/api/settings/models/catalog?${q}`);
                    let data = null;
                    try {
                        data = await r.json();
                    } catch {
                        data = null;
                    }
                    if (data && typeof data === 'object' && data.provider) {
                        setCatalogs((prev) => ({ ...prev, [p]: data }));
                    }
                    return data;
                } catch {
                    return null;
                } finally {
                    setLoading((prev) => ({ ...prev, [p]: false }));
                    delete inflight.current[p];
                }
            })();
            inflight.current[p] = promise;
            return promise;
        },
        [base],
    );

    return { catalogs, loading, fetchCatalog };
}

/** Merge catalog rows, saved presets, and the current value into CustomSelect options. */
export function modelOptionsFromCatalog(catalog, presets, currentModel, { customValue }) {
    const seen = new Set();
    const out = [];
    const add = (id, label) => {
        const v = String(id || '').trim();
        if (!v || seen.has(v)) return;
        seen.add(v);
        out.push({ value: v, label: label || v });
    };
    if (currentModel) add(currentModel, currentModel);
    const rows = Array.isArray(catalog?.models) ? catalog.models : [];
    const liveLarge = catalog?.source === 'live' && rows.length > 15;
    for (const row of rows) {
        if (!row || typeof row !== 'object') continue;
        const id = String(row.id || '').trim();
        if (!id) continue;
        const label = String(row.label || id).trim();
        add(id, label !== id ? `${label} · ${id}` : id);
    }
    if (!liveLarge) {
        for (const m of presets || []) add(m, m);
    }
    out.push({ value: customValue, label: 'Custom…' });
    return out;
}

/** Per-million-token hint from OpenRouter catalog pricing (USD). */
export function catalogPricingPer1k(catalog, modelId) {
    const id = String(modelId || '').trim();
    if (!id) return null;
    const row = (catalog?.models || []).find((m) => m && m.id === id);
    const p = row?.pricing;
    if (!p || typeof p !== 'object') return null;
    const prompt = Number(p.prompt);
    const completion = Number(p.completion);
    if (!Number.isFinite(prompt) && !Number.isFinite(completion)) return null;
    return [
        Number.isFinite(prompt) ? prompt * 1000 : 0,
        Number.isFinite(completion) ? completion * 1000 : 0,
    ];
}
