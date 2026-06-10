import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';

const DEFAULT_TIER = { name: 'Standard', triggers: [''], cost: 10, cooldown: 0 };

export function simulationFromConfig(cfg) {
    const c = cfg || {};
    const sm = c.system_math || {};
    const nce = c.nce || {};
    const term = c.terminology || {};
    return {
        systemDirective: c.system_directive || '',
        narratorStyle: c.narrator_style || '',
        forbiddenWords: Array.isArray(c.forbidden_words) ? c.forbidden_words.join('\n') : '',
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
        forbidden_words: String(sim.forbiddenWords || '')
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean),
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

export default function WorldSimulationPanel({ sim, onChange, showMechanics, showLore }) {
    const set = (patch) => onChange({ ...sim, ...patch });
    const setTerm = (key, val) => set({ terminology: { ...sim.terminology, [key]: val } });
    const setTier = (i, patch) => {
        const next = [...(sim.abilityTiers || [])];
        next[i] = { ...next[i], ...patch };
        set({ abilityTiers: next });
    };

    return (
        <>
            <section className="et-studio-section">
                <h3 className="et-studio-h3">Simulation</h3>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">System directive</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={sim.systemDirective}
                        placeholder="What this world simulates and what the engine must track."
                        onChange={(e) => set({ systemDirective: e.target.value })}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Narrator style</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={sim.narratorStyle}
                        placeholder="Genre voice, pacing, comic-book SFX, etc."
                        onChange={(e) => set({ narratorStyle: e.target.value })}
                    />
                </label>
                <label className="et-studio-field">
                    <span className="et-studio-field__l">Forbidden words</span>
                    <textarea
                        className="et-studio-textarea"
                        rows={3}
                        value={sim.forbiddenWords}
                        placeholder={'magic\nmana\nthe air shimmers'}
                        onChange={(e) => set({ forbiddenWords: e.target.value })}
                    />
                    <span className="et-studio-field__hint">One phrase per line.</span>
                </label>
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
            </section>

            {showMechanics ? (
                <section className="et-studio-section">
                    <h3 className="et-studio-h3">Combat math</h3>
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
                    <p className="et-studio-muted et-studio-field__hint">
                        Technique names are matched against <strong>triggers</strong> (first matching tier wins).
                        <strong> Cost</strong> = energy stat deducted (e.g. 10 Willpower).
                        <strong> CD</strong> = turns before reuse (e.g. 3) — not a tier index.
                        Empty triggers = catch-all tier.
                    </p>
                    <div className="et-studio-tier-table-wrap">
                        <table className="et-studio-tier-table" aria-label="Ability tiers">
                            <thead>
                                <tr>
                                    <th scope="col">Tier name</th>
                                    <th scope="col">Triggers (comma-separated)</th>
                                    <th scope="col" title="Energy deducted per use">Cost</th>
                                    <th scope="col" title="Turns before reuse">CD</th>
                                    <th scope="col" className="et-studio-tier-table__actions-col" aria-label="Actions" />
                                </tr>
                            </thead>
                            <tbody>
                                {(sim.abilityTiers || []).map((tier, i) => (
                                    <tr key={i}>
                                        <td>
                                            <input
                                                className="et-studio-input et-studio-tier-table__input"
                                                aria-label={`Tier ${i + 1} name`}
                                                placeholder="Basic Move"
                                                value={tier.name || ''}
                                                onChange={(e) => setTier(i, { name: e.target.value })}
                                            />
                                        </td>
                                        <td>
                                            <input
                                                className="et-studio-input et-studio-tier-table__input"
                                                aria-label={`Tier ${i + 1} triggers`}
                                                placeholder="strike, block"
                                                value={Array.isArray(tier.triggers) ? tier.triggers.join(', ') : ''}
                                                onChange={(e) => setTier(i, { triggers: e.target.value.split(',').map((s) => s.trim()) })}
                                            />
                                        </td>
                                        <td>
                                            <input
                                                className="et-studio-input et-studio-tier-table__input et-studio-tier-table__input--num"
                                                aria-label={`Tier ${i + 1} cost`}
                                                type="number"
                                                min={0}
                                                value={tier.cost ?? 0}
                                                onChange={(e) => setTier(i, { cost: e.target.value })}
                                            />
                                        </td>
                                        <td>
                                            <input
                                                className="et-studio-input et-studio-tier-table__input et-studio-tier-table__input--num"
                                                aria-label={`Tier ${i + 1} cooldown`}
                                                type="number"
                                                min={0}
                                                value={tier.cooldown ?? 0}
                                                onChange={(e) => setTier(i, { cooldown: e.target.value })}
                                            />
                                        </td>
                                        <td className="et-studio-tier-table__actions-col">
                                            <GhostButton
                                                type="button"
                                                className="et-icon-action et-icon-action--remove et-studio-tier-table__remove"
                                                onClick={() => set({ abilityTiers: (sim.abilityTiers || []).filter((_, j) => j !== i) })}
                                                title="Remove tier"
                                                aria-label={`Remove tier ${i + 1}`}
                                            >
                                                <Icons.Trash aria-hidden />
                                            </GhostButton>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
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
                </section>
            ) : null}

            {showLore ? (
                <section className="et-studio-section">
                    <h3 className="et-studio-h3">Lore retrieval (NCE)</h3>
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
                </section>
            ) : null}
        </>
    );
}
