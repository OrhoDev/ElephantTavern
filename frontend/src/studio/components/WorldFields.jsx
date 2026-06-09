import CustomSelect from '../../components/ui/CustomSelect';

export default function WorldFields({ schemaDefs, values, onChange }) {
    if (!schemaDefs?.length) return null;

    const setField = (name, v) => {
        onChange({ ...values, [name]: v });
    };

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">World fields</h3>
            <p className="et-studio-muted et-studio-muted--tight">
                Values from your world&apos;s character schema. Saved on this card and shown to the narrator when Lore is on.
            </p>
            {schemaDefs.map((def) => {
                const n = def.name;
                const t = (def.type || 'text').toLowerCase();
                const val = values[n] ?? '';
                if (t === 'number') {
                    return (
                        <label key={n} className="et-studio-field">
                            <span className="et-studio-field__l">{n}</span>
                            <input
                                type="number"
                                className="et-studio-input"
                                value={val === '' ? '' : val}
                                onChange={(e) => setField(n, e.target.value === '' ? '' : Number(e.target.value))}
                            />
                        </label>
                    );
                }
                if (t === 'enum') {
                    const opts = Array.isArray(def.values) ? def.values : [];
                    return (
                        <label key={n} className="et-studio-field">
                            <span className="et-studio-field__l">{n}</span>
                            <CustomSelect
                                value={String(val)}
                                onChange={(v) => setField(n, v)}
                                options={[
                                    { label: '—', value: '' },
                                    ...opts.map((o) => ({ label: o, value: o })),
                                ]}
                            />
                        </label>
                    );
                }
                if (t === 'list') {
                    const s = Array.isArray(val) ? val.join(', ') : String(val ?? '');
                    return (
                        <label key={n} className="et-studio-field">
                            <span className="et-studio-field__l">{n}</span>
                            <input
                                type="text"
                                className="et-studio-input"
                                value={s}
                                onChange={(e) =>
                                    setField(
                                        n,
                                        e.target.value
                                            .split(',')
                                            .map((x) => x.trim())
                                            .filter(Boolean),
                                    )
                                }
                            />
                        </label>
                    );
                }
                return (
                    <label key={n} className="et-studio-field">
                        <span className="et-studio-field__l">{n}</span>
                        <input
                            type="text"
                            className="et-studio-input"
                            value={String(val ?? '')}
                            onChange={(e) => setField(n, e.target.value)}
                        />
                    </label>
                );
            })}
        </section>
    );
}
