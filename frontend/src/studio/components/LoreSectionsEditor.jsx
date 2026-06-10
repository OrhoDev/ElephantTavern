import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';

const SECTION_PRESETS = [
    { key: 'setting', label: 'Setting' },
    { key: 'factions', label: 'Factions' },
    { key: 'physics', label: 'Physics / rules' },
    { key: 'physics_and_combat', label: 'Physics & combat' },
    { key: 'locations', label: 'Locations' },
    { key: 'items_and_inventory', label: 'Items & inventory' },
];

export function loreSectionsFromWorldRules(wr) {
    const out = [];
    const skip = new Set(['intro_message', 'world_name']);
    for (const [k, v] of Object.entries(wr || {})) {
        if (k === 'sections' && v && typeof v === 'object' && !Array.isArray(v)) {
            for (const [sk, sv] of Object.entries(v)) {
                if (typeof sv === 'string' && sv.trim()) out.push({ key: sk, text: sv });
            }
            continue;
        }
        if (skip.has(k) || typeof v !== 'string' || !v.trim()) continue;
        out.push({ key: k, text: v });
    }
    return out;
}

export default function LoreSectionsEditor({ sections, onChange }) {
    const update = (i, patch) => onChange(sections.map((row, j) => (j === i ? { ...row, ...patch } : row)));
    const remove = (i) => onChange(sections.filter((_, j) => j !== i));
    const add = (key = '') => onChange([...sections, { key, text: '' }]);

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Lore sections</h3>
            <p className="et-studio-muted et-studio-field__hint">
                One topic per section. <strong>Section id</strong> → key in world.json (e.g. <code>factions</code>).
                <strong> Text</strong> is plain prose — bullets and line breaks are fine.
            </p>
            <details className="et-studio-schema-example">
                <summary className="et-studio-muted et-studio-schema-example__summary">What section text looks like</summary>
                <pre className="et-studio-lore-example">{`Section id: factions

Text:
1. Sex Bob-omb — indie band (Stephen, Kim, Scott).
2. League of Evil Exes — syndicate of Ramona's exes.
3. The Clash at Demonhead — sell-out band led by Envy Adams.`}</pre>
            </details>
            <div className="et-studio-lore-presets">
                {SECTION_PRESETS.map((p) => (
                    <GhostButton
                        key={p.key}
                        type="button"
                        className="et-studio-btn et-studio-btn--sm"
                        disabled={sections.some((s) => s.key === p.key)}
                        onClick={() => add(p.key)}
                        title={`Add ${p.label} section`}
                    >
                        <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                        {p.label}
                    </GhostButton>
                ))}
                <GhostButton
                    type="button"
                    className="et-studio-btn et-studio-btn--sm"
                    onClick={() => add('')}
                    title="Add custom section"
                >
                    <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                    Custom
                </GhostButton>
            </div>
            <div className="et-studio-lore-sections">
                {sections.length === 0 ? (
                    <p className="et-studio-muted">No sections yet. Add one above or paste JSON bulk mode.</p>
                ) : null}
                {sections.map((row, i) => (
                    <div key={`${row.key}-${i}`} className="et-studio-lore-section-card">
                        <label className="et-studio-field et-studio-field--inline">
                            <span className="et-studio-field__l">Section id</span>
                            <input
                                className="et-studio-input et-studio-input--sm"
                                value={row.key}
                                placeholder="factions"
                                spellCheck={false}
                                onChange={(e) => update(i, { key: e.target.value })}
                            />
                        </label>
                        <label className="et-studio-field">
                            <span className="et-studio-field__l">Text</span>
                            <textarea
                                className="et-studio-textarea"
                                rows={4}
                                value={row.text}
                                placeholder={'Mid-2000s Toronto. Winters are brutal...\n\n1. Sex Bob-omb — indie band...\n2. League of Evil Exes — ...'}
                                onChange={(e) => update(i, { text: e.target.value })}
                            />
                        </label>
                        <GhostButton
                            type="button"
                            className="et-icon-action et-icon-action--remove"
                            onClick={() => remove(i)}
                            title="Remove section"
                            aria-label="Remove section"
                        >
                            <Icons.Trash aria-hidden />
                        </GhostButton>
                    </div>
                ))}
            </div>
        </section>
    );
}
