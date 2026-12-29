import { useEffect, useState } from 'react';
import EntityCombobox from '../../components/ui/EntityCombobox';
import GhostButton from '../../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';
import StudioHint from './StudioHint';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import { jsonEditorValue, joinNarratorBrief, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const DEFAULT_TIER = { name: 'Standard', triggers: [''], cost: 10, cooldown: 0 };

/** Lowest and highest roll per damage level. Same defaults as engine/vitals_apply.py. */
const DAMAGE_LEVELS = [['minor', 'Minor', 3, 8], ['medium', 'Medium', 12, 20], ['major', 'Major', 25, 40]];

function damageRangesFromConfig(saved) {
    return Object.fromEntries(DAMAGE_LEVELS.map(([level, , low, high]) => {
        const raw = saved?.[level];
        if (Array.isArray(raw) && raw.length === 2) return [level, [...raw]];
        return [level, typeof raw === 'number' ? [raw, raw] : [low, high]];
    }));
}

function damageRangesToConfig(ranges) {
    const full = damageRangesFromConfig(ranges);
    return Object.fromEntries(DAMAGE_LEVELS.map(([level, , low, high]) => {
        const pair = full[level].map((v, i) => (v === '' || !Number.isFinite(Number(v)) ? [low, high][i] : Math.max(0, Math.round(Number(v)))));
        return [level, pair.sort((a, b) => a - b)];
    }));
}

function barLabel(id, catalog) {
    const key = String(id || '').trim();
    if (!key) return '';
    const named = String(catalog?.[key]?.name || '').trim();
    if (named) return named;
    return key
        .split(/[_-]+/)
        .filter(Boolean)
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' ') || key;
}

export function formatForbiddenWords(words) {
    if (!Array.isArray(words)) return '';
    return words.map((w) => String(w).trim()).filter(Boolean).join(', ');
}

export function parseForbiddenWords(raw) {
    return String(raw || '')
        .split(/[\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
}

export function simulationFromConfig(cfg) {
    const c = cfg || {};
    const sm = c.system_math || {};
    const nce = c.nce || {};
    const term = c.terminology || {};
    return {
        systemDirective: joinNarratorBrief(c.system_directive, c.narrator_style),
        forbiddenWords: formatForbiddenWords(c.forbidden_words),
        terminology: {
            magic_system: term.magic_system || '',
            ultimate_move: term.ultimate_move || '',
            energy: term.energy || '',
        },
        healthStat: sm.health_stat || 'HP',
        energyStat: sm.energy_stat || 'Energy',
        baseMaxHealth: sm.base_max_health ?? 100,
        baseMaxEnergy: sm.base_max_energy ?? 100,
        damageRanges: damageRangesFromConfig(sm.damage_tiers),
        abilityTiers: Array.isArray(sm.ability_tiers) && sm.ability_tiers.length
            ? sm.ability_tiers
            : [{ ...DEFAULT_TIER }],
        nceEnabled: nce.enabled !== false,
        nceScanDepth: nce.scan_depth ?? 4,
        nceMaxBudget: nce.max_token_budget ?? 1200,
        nceDecay: nce.decay_rate ?? 0.65,
        resourceBars: attachedBarIds(c),
    };
}

function attachedBarIds(cfg) {
    const listed = cfg?.resource_bars;
    if (Array.isArray(listed)) {
        return listed.map((id) => String(id || '').trim()).filter(Boolean).slice(0, 4);
    }
    const resources = cfg?.ui_config?.resources;
    if (!Array.isArray(resources)) return [];
    return resources
        .map((row) => String(row?.bar_id || '').trim())
        .filter(Boolean)
        .slice(0, 4);
}

export function configPatchFromSimulation(sim) {
    const tiers = (sim.abilityTiers || []).map((t) => ({
        name: String(t.name || 'Standard'),
        triggers: Array.isArray(t.triggers)
            ? t.triggers
            : String(t.triggers || '').split(',').map((s) => s.trim()).filter(Boolean),
        cost: Number(t.cost) || 0,
        cooldown: Number(t.cooldown) || 0,
    }));
    return {
        system_directive: sim.systemDirective || '',
        narrator_style: '',
        forbidden_words: parseForbiddenWords(sim.forbiddenWords),
        terminology: {
            magic_system: sim.terminology?.magic_system || 'Abilities',
            ultimate_move: sim.terminology?.ultimate_move || 'Ultimate',
            energy: sim.terminology?.energy || 'Energy',
        },
        system_math: {
            health_stat: sim.healthStat || 'HP',
            energy_stat: sim.energyStat || 'Energy',
            base_max_health: Number(sim.baseMaxHealth) || 100,
            base_max_energy: Number(sim.baseMaxEnergy) || 100,
            damage_tiers: damageRangesToConfig(sim.damageRanges),
            ability_tiers: tiers.length ? tiers : [{ ...DEFAULT_TIER }],
            trait_overrides: {},
        },
        nce: {
            enabled: !!sim.nceEnabled,
            scan_depth: Number(sim.nceScanDepth) || 4,
            max_token_budget: Number(sim.nceMaxBudget) || 1200,
            decay_rate: Number(sim.nceDecay) || 0.65,
        },
        resource_bars: Array.isArray(sim.resourceBars)
            ? sim.resourceBars.map((id) => String(id || '').trim()).filter(Boolean).slice(0, 4)
            : [],
    };
}

export function WorldLoreLayersPanel({
    sim,
    onChange,
    showMechanics,
    onMechanicsChange,
}) {
    const set = (patch) => onChange({ ...sim, ...patch });

    return (
        <StudioPanelGroup
            title="Layers"
            mark="Optional"
            hint="Combat rules and lore retrieval."
            defaultOpen={false}
        >
            <div className="et-studio-toggles">
                <label className="et-studio-check">
                    <input
                        type="checkbox"
                        checked={!!showMechanics}
                        onChange={(e) => onMechanicsChange?.(e.target.checked)}
                    />
                    Mechanics
                </label>
                <label className="et-studio-check">
                    <input type="checkbox" checked={!!sim.nceEnabled} onChange={(e) => set({ nceEnabled: e.target.checked })} />
                    Lore retrieval
                </label>
            </div>
            {sim.nceEnabled ? (
                <div className="et-studio-terminology-row">
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Scan depth</span>
                        <input className="et-studio-input et-studio-input--narrow" type="number" min={1} max={20} value={sim.nceScanDepth} onChange={(e) => set({ nceScanDepth: e.target.value })} />
                    </label>
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Token budget</span>
                        <input className="et-studio-input et-studio-input--narrow" type="number" min={200} max={8000} value={sim.nceMaxBudget} onChange={(e) => set({ nceMaxBudget: e.target.value })} />
                    </label>
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Decay rate</span>
                        <input className="et-studio-input et-studio-input--narrow" type="number" min={0} max={1} step={0.05} value={sim.nceDecay} onChange={(e) => set({ nceDecay: e.target.value })} />
                    </label>
                </div>
            ) : null}
        </StudioPanelGroup>
    );
}

export default function WorldSimulationPanel({
    apiBase = '',
    sim,
    onChange,
    showMechanics,
    introMessage = '',
    onIntroMessageChange,
    onImportConfig,
    getConfigSnapshot,
    onConfigJsonApply,
    onJsonModeChange,
}) {
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');
    const [barCatalog, setBarCatalog] = useState({});

    useEffect(() => {
        const base = String(apiBase || '').replace(/\/$/, '');
        if (!base || !showMechanics) return undefined;
        let cancelled = false;
        (async () => {
            try {
                const r = await fetch(`${base}/api/library/bars`);
                if (!r.ok) return;
                const rows = await r.json();
                if (cancelled || !Array.isArray(rows)) return;
                const next = {};
                for (const row of rows) {
                    const id = String(row?.id || '').trim();
                    if (!id) continue;
                    next[id] = row;
                }
                setBarCatalog(next);
            } catch {
                /* keep last catalog */
            }
        })();
        return () => {
            cancelled = true;
        };
    }, [apiBase, showMechanics]);

    const set = (patch) => onChange({ ...sim, ...patch });
    const setTerm = (key, val) => set({ terminology: { ...sim.terminology, [key]: val } });
    const setTier = (i, patch) => {
        const next = [...(sim.abilityTiers || [])];
        next[i] = { ...next[i], ...patch };
        set({ abilityTiers: next });
    };

    const toggleJson = () => {
        if (jsonMode) {
            if (jsonText.trim() && typeof onConfigJsonApply === 'function') {
                try {
                    const parsed = JSON.parse(jsonText);
                    const err = onConfigJsonApply(parsed);
                    if (typeof err === 'string' && err) {
                        setJsonErr(err);
                        return;
                    }
                    setJsonErr('');
                } catch (e) {
                    setJsonErr(e?.message || 'Invalid JSON');
                    return;
                }
            }
            setJsonMode(false);
            onJsonModeChange?.(false);
            return;
        }
        const snap = typeof getConfigSnapshot === 'function' ? getConfigSnapshot() : {};
        setJsonText(jsonEditorValue(snap));
        setJsonErr('');
        setJsonMode(true);
        onJsonModeChange?.(true);
    };

    const simulationForm = (
        <>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">
                        Narrator orders
                        <StudioHint text="What to simulate and how to write." />
                    </span>
                    <textarea
                        className="et-studio-textarea"
                        rows={5}
                        value={sim.systemDirective}
                        placeholder="You simulate this world. Track HP, energy, cooldowns, and consequences. Grounded sensory prose; short sentences under pressure."
                        onChange={(e) => set({ systemDirective: e.target.value })}
                    />
                </label>
                {typeof onIntroMessageChange === 'function' ? (
                    <label className="et-studio-field">
                        <span className="et-studio-field__l">Opening line</span>
                        <textarea
                            className="et-studio-textarea"
                            rows={3}
                            placeholder="Rain hammers the rooftop as you step inside..."
                            value={introMessage}
                            onChange={(e) => onIntroMessageChange(e.target.value)}
                        />
                    </label>
                ) : null}
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Forbidden words</span>
                    <input
                        type="text"
                        className="et-studio-input"
                        value={sim.forbiddenWords}
                        placeholder="magic, mana, the air shimmers"
                        onChange={(e) => set({ forbiddenWords: e.target.value })}
                    />
                </label>
        </>
    );

    return (
        <>
            <StudioPanelGroup
                title="Simulation"
                mark="Optional"
                hint="Narrator and system behavior."
                actions={onImportConfig ? <JsonToggleButton active={jsonMode} onClick={toggleJson} title="Paste config.json" /> : null}
            >
                {jsonMode ? (
                    <JsonEditorPane
                        value={jsonText}
                        onChange={(e) => { setJsonText(e.target.value); setJsonErr(''); }}
                        error={jsonErr}
                        placeholder={WORLD_JSON_EXAMPLES.config}
                    />
                ) : simulationForm}
            </StudioPanelGroup>

            {showMechanics ? (
                <StudioPanelGroup
                    title="Combat"
                    mark="Optional"
                    hint="Energy costs for named techniques."
                    defaultOpen={false}
                >
                    <div className="et-studio-terminology-row">
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Magic label</span>
                            <input className="et-studio-input" value={sim.terminology?.magic_system || ''} onChange={(e) => setTerm('magic_system', e.target.value)} />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Ultimate label</span>
                            <input className="et-studio-input" value={sim.terminology?.ultimate_move || ''} onChange={(e) => setTerm('ultimate_move', e.target.value)} />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Energy label</span>
                            <input className="et-studio-input" value={sim.terminology?.energy || ''} onChange={(e) => setTerm('energy', e.target.value)} />
                        </label>
                    </div>
                    <div className="et-studio-terminology-row">
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Health stat</span>
                            <input className="et-studio-input" value={sim.healthStat} onChange={(e) => set({ healthStat: e.target.value })} />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Energy stat</span>
                            <input className="et-studio-input" value={sim.energyStat} onChange={(e) => set({ energyStat: e.target.value })} />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Base max HP</span>
                            <input className="et-studio-input et-studio-input--narrow" type="number" value={sim.baseMaxHealth} onChange={(e) => set({ baseMaxHealth: e.target.value })} />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Base max energy</span>
                            <input className="et-studio-input et-studio-input--narrow" type="number" value={sim.baseMaxEnergy} onChange={(e) => set({ baseMaxEnergy: e.target.value })} />
                        </label>
                    </div>
                    <div className="et-studio-terminology-row">
                        {DAMAGE_LEVELS.map(([level, label]) => (
                            <div key={level} className="et-studio-field">
                                <span className="et-studio-field__l">{`${label} damage`}</span>
                                <div className="et-mech-flat__row" title="Each hit rolls a number in this range">
                                    {['lowest', 'highest'].map((end, i) => (
                                        <input
                                            key={end}
                                            type="number"
                                            min={0}
                                            className="et-studio-input et-mech-flat__num"
                                            value={damageRangesFromConfig(sim.damageRanges)[level][i]}
                                            aria-label={`${label} damage, ${end}`}
                                            onChange={(e) => {
                                                const ranges = damageRangesFromConfig(sim.damageRanges);
                                                ranges[level][i] = e.target.value;
                                                set({ damageRanges: ranges });
                                            }}
                                        />
                                    ))}
                                </div>
                            </div>
                        ))}
                    </div>
                    <div className="et-studio-field">
                        <span className="et-studio-field__l">Bars</span>
                        <EtRowList>
                            {(sim.resourceBars || []).map((id) => {
                                const label = barLabel(id, barCatalog);
                                return (
                                    <EtRowItem key={id}>
                                        <EtRow
                                            size="sm"
                                            actions={(
                                                <GhostButton
                                                    type="button"
                                                    className="et-icon-action et-icon-action--remove"
                                                    title="Detach bar"
                                                    aria-label={`Detach ${label}`}
                                                    onClick={() => set({
                                                        resourceBars: (sim.resourceBars || []).filter((row) => row !== id),
                                                    })}
                                                >
                                                    <Icons.Trash aria-hidden />
                                                </GhostButton>
                                            )}
                                        >
                                            <span className="et-row__title">{label}</span>
                                        </EtRow>
                                    </EtRowItem>
                                );
                            })}
                        </EtRowList>
                        {(sim.resourceBars || []).length < 4 ? (
                            <EntityCombobox
                                apiBase={apiBase}
                                endpoint="/api/library/bars"
                                placeholder="Attach a bar…"
                                onCreatenew={() => {
                                    window.dispatchEvent(new CustomEvent('forge', { detail: 'bar' }));
                                }}
                                onSelect={(row) => {
                                    const id = String(row?.id || '').trim();
                                    if (!id) return;
                                    const current = sim.resourceBars || [];
                                    if (current.includes(id) || current.length >= 4) return;
                                    if (row && typeof row === 'object') {
                                        setBarCatalog((prev) => ({ ...prev, [id]: row }));
                                    }
                                    set({ resourceBars: [...current, id] });
                                }}
                            />
                        ) : null}
                    </div>
                    <div className="et-studio-tier-list">
                        <div className="et-studio-tier-list__columns" aria-hidden>
                            <span>Move name</span>
                            <span>Triggers</span>
                            <span title="Energy deducted per use">Cost</span>
                            <span title="Turns before reuse">CD</span>
                        </div>
                        <EtRowList>
                            {(sim.abilityTiers || []).map((tier, i) => (
                                <EtRowItem key={i}>
                                    <EtRow
                                        size="sm"
                                        className="et-row--flush"
                                        actions={(
                                            <GhostButton
                                                type="button"
                                                className="et-icon-action et-icon-action--remove"
                                                onClick={() => set({ abilityTiers: (sim.abilityTiers || []).filter((_, j) => j !== i) })}
                                                title="Remove move"
                                                aria-label={`Remove move ${i + 1}`}
                                            >
                                                <Icons.Trash aria-hidden />
                                            </GhostButton>
                                        )}
                                    >
                                        <div className="et-studio-tier-row__grid">
                                            <input
                                                className="et-studio-input et-studio-input--sm"
                                                aria-label={`Move ${i + 1} name`}
                                                placeholder="Basic Move"
                                                value={tier.name || ''}
                                                onChange={(e) => setTier(i, { name: e.target.value })}
                                            />
                                            <input
                                                className="et-studio-input et-studio-input--sm"
                                                aria-label={`Move ${i + 1} triggers`}
                                                placeholder="strike, block"
                                                value={Array.isArray(tier.triggers) ? tier.triggers.join(', ') : ''}
                                                onChange={(e) => setTier(i, { triggers: e.target.value.split(',').map((s) => s.trim()) })}
                                            />
                                            <input
                                                className="et-studio-input et-studio-input--sm et-studio-tier-row__num"
                                                aria-label={`Move ${i + 1} cost`}
                                                type="number"
                                                min={0}
                                                value={tier.cost ?? 0}
                                                onChange={(e) => setTier(i, { cost: e.target.value })}
                                            />
                                            <input
                                                className="et-studio-input et-studio-input--sm et-studio-tier-row__num"
                                                aria-label={`Move ${i + 1} cooldown`}
                                                type="number"
                                                min={0}
                                                value={tier.cooldown ?? 0}
                                                onChange={(e) => setTier(i, { cooldown: e.target.value })}
                                            />
                                        </div>
                                    </EtRow>
                                </EtRowItem>
                            ))}
                        </EtRowList>
                    </div>
                    <GhostButton
                        type="button"
                        className="et-icon-action"
                        onClick={() => set({ abilityTiers: [...(sim.abilityTiers || []), { ...DEFAULT_TIER }] })}
                        title="Add move"
                        aria-label="Add move"
                    >
                        <Icons.Plus aria-hidden />
                    </GhostButton>
                </StudioPanelGroup>
            ) : null}
        </>
    );
}
