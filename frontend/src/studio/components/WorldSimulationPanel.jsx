import { useState } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';
import { JsonToggleButton, JsonEditorPane } from './JsonPasteImport';
import { useDebouncedEffect } from '../utils/useDebouncedEffect';
import { jsonEditorValue, WORLD_JSON_EXAMPLES } from '../utils/_worldImport';

const DEFAULT_TIER = { name: 'Standard', triggers: [''], cost: 10, cooldown: 0 };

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
        systemDirective: c.system_directive || '',
        narratorStyle: c.narrator_style || '',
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
        abilityTiers: Array.isArray(sm.ability_tiers) && sm.ability_tiers.length
            ? sm.ability_tiers
            : [{ ...DEFAULT_TIER }],
        nceEnabled: nce.enabled !== false,
        nceScanDepth: nce.scan_depth ?? 4,
        nceMaxBudget: nce.max_token_budget ?? 1200,
        nceDecay: nce.decay_rate ?? 0.65,
    };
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
        narrator_style: sim.narratorStyle || '',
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
            ability_tiers: tiers.length ? tiers : [{ ...DEFAULT_TIER }],
            trait_overrides: {},
        },
        nce: {
            enabled: !!sim.nceEnabled,
            scan_depth: Number(sim.nceScanDepth) || 4,
            max_token_budget: Number(sim.nceMaxBudget) || 1200,
            decay_rate: Number(sim.nceDecay) || 0.65,
        },
    };
}

export function WorldLoreLayersPanel({
    sim,
    onChange,
    showMechanics,
    showLore,
    onMechanicsChange,
    onLoreChange,
}) {
    const set = (patch) => onChange({ ...sim, ...patch });

    return (
        <StudioPanelGroup title="Lore and Mechanics" defaultOpen={false}>
            <div className="et-studio-toggles">
                <label className="et-studio-check">
                    <input
                        type="checkbox"
                        checked={!!showMechanics}
                        onChange={(e) => onMechanicsChange?.(e.target.checked)}
                    />
                    Mechanics layer
                </label>
                <label className="et-studio-check">
                    <input
                        type="checkbox"
                        checked={!!showLore}
                        onChange={(e) => onLoreChange?.(e.target.checked)}
                    />
                    Lore layer
                </label>
            </div>
            {showLore ? (
                <>
                    <label className="et-studio-check">
                        <input type="checkbox" checked={!!sim.nceEnabled} onChange={(e) => set({ nceEnabled: e.target.checked })} />
                        Enable lore retrieval
                    </label>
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
                </>
            ) : null}
        </StudioPanelGroup>
    );
}

export default function WorldSimulationPanel({
    sim,
    onChange,
    showMechanics,
    introMessage = '',
    onIntroMessageChange,
    onImportConfig,
    getConfigSnapshot,
    onConfigJsonPersist,
    onJsonModeChange,
}) {
    const [jsonMode, setJsonMode] = useState(false);
    const [jsonText, setJsonText] = useState('');
    const [jsonErr, setJsonErr] = useState('');

    const set = (patch) => onChange({ ...sim, ...patch });
    const setTerm = (key, val) => set({ terminology: { ...sim.terminology, [key]: val } });
    const setTier = (i, patch) => {
        const next = [...(sim.abilityTiers || [])];
        next[i] = { ...next[i], ...patch };
        set({ abilityTiers: next });
    };

    const toggleJson = () => {
        if (jsonMode) {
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

    useDebouncedEffect(() => {
        if (!jsonMode || !jsonText.trim() || typeof onConfigJsonPersist !== 'function') return;
        try {
            const parsed = JSON.parse(jsonText);
            void (async () => {
                const err = await onConfigJsonPersist(parsed);
                if (typeof err === 'string' && err) setJsonErr(err);
                else setJsonErr('');
            })();
        } catch (e) {
            setJsonErr(e?.message || 'Invalid JSON');
        }
    }, [jsonMode, jsonText, onConfigJsonPersist], 700);

    const simulationForm = (
        <>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">System directive</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={sim.systemDirective}
                        placeholder="Track HP, energy, cooldowns, domain rules..."
                        onChange={(e) => set({ systemDirective: e.target.value })}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Narrator style</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={sim.narratorStyle}
                        placeholder="Tense third-person, clipped sentences, SFX in caps..."
                        onChange={(e) => set({ narratorStyle: e.target.value })}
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
                    <span className="et-studio-field__hint">Separate with commas</span>
                </label>
        </>
    );

    return (
        <>
            <StudioPanelGroup
                title="Simulation"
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
                <StudioPanelGroup title="Combat" defaultOpen={false}>
                    <div className="et-studio-combat-fields">
                        <div className="et-studio-combat-fields__row">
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
                        <div className="et-studio-combat-fields__row">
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
                    </div>
                    <p className="et-studio-muted et-studio-field__hint">
                        Technique names match trigger words, cost drains energy, CD is turns until reuse, empty triggers = catch-all tier
                    </p>
                    <div className="et-studio-tier-list">
                        <div className="et-studio-tier-list__columns" aria-hidden>
                            <span>Tier name</span>
                            <span>Triggers</span>
                            <span title="Energy deducted per use">Cost</span>
                            <span title="Turns before reuse">CD</span>
                        </div>
                        <EtRowList>
                            {(sim.abilityTiers || []).map((tier, i) => (
                                <EtRowItem key={i}>
                                    <EtRow
                                        size="sm"
                                        actions={(
                                            <GhostButton
                                                type="button"
                                                className="et-icon-action et-icon-action--remove"
                                                onClick={() => set({ abilityTiers: (sim.abilityTiers || []).filter((_, j) => j !== i) })}
                                                title="Remove tier"
                                                aria-label={`Remove tier ${i + 1}`}
                                            >
                                                <Icons.Trash aria-hidden />
                                            </GhostButton>
                                        )}
                                    >
                                        <div className="et-studio-tier-row__grid">
                                            <input
                                                className="et-studio-input et-studio-input--sm"
                                                aria-label={`Tier ${i + 1} name`}
                                                placeholder="Basic Move"
                                                value={tier.name || ''}
                                                onChange={(e) => setTier(i, { name: e.target.value })}
                                            />
                                            <input
                                                className="et-studio-input et-studio-input--sm"
                                                aria-label={`Tier ${i + 1} triggers`}
                                                placeholder="strike, block"
                                                value={Array.isArray(tier.triggers) ? tier.triggers.join(', ') : ''}
                                                onChange={(e) => setTier(i, { triggers: e.target.value.split(',').map((s) => s.trim()) })}
                                            />
                                            <input
                                                className="et-studio-input et-studio-input--sm et-studio-tier-row__num"
                                                aria-label={`Tier ${i + 1} cost`}
                                                type="number"
                                                min={0}
                                                value={tier.cost ?? 0}
                                                onChange={(e) => setTier(i, { cost: e.target.value })}
                                            />
                                            <input
                                                className="et-studio-input et-studio-input--sm et-studio-tier-row__num"
                                                aria-label={`Tier ${i + 1} cooldown`}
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
                        title="Add tier"
                        aria-label="Add tier"
                    >
                        <Icons.Plus aria-hidden />
                    </GhostButton>
                </StudioPanelGroup>
            ) : null}
        </>
    );
}
