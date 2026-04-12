export default function SchemaEditor({ rows, onChange }) {
    const update = (i, patch) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));
    const add = () => onChange([...rows, { name: '', type: 'text', values: [] }]);

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Character schema</h3>
            <p className="et-studio-muted et-studio-muted--tight">
                Extra fields for characters in this world. Enum values: comma-separated in the values box.
            </p>
            <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <ul className="et-studio-schema-list">
                    {rows.map((row, i) => (
                        <li key={i} className="et-studio-schema-row">
                        <input
                            type="text"
                            className="et-studio-input et-studio-input--sm"
                            placeholder="field name"
                            value={row.name}
                            onChange={(e) => update(i, { name: e.target.value })}
                        />
                        <select
                            className="et-studio-input et-studio-input--sm"
                            value={row.type || 'text'}
                            onChange={(e) => update(i, { type: e.target.value })}
                        >
                            <option value="text">text</option>
                            <option value="number">number</option>
                            <option value="enum">enum</option>
                            <option value="list">list</option>
                        </select>
                        {(row.type || 'text') === 'enum' ? (
                            <input
                                type="text"
                                className="et-studio-input et-studio-input--grow"
                                placeholder="a, b, c"
                                value={Array.isArray(row.values) ? row.values.join(', ') : ''}
                                onChange={(e) =>
                                    update(i, {
                                        values: e.target.value
                                            .split(',')
                                            .map((s) => s.trim())
                                            .filter(Boolean),
                                    })
                                }
                            />
                        ) : (
                            <span className="et-studio-schema-spacer" />
                        )}
                        <button type="button" className="et-studio-icon-btn" onClick={() => remove(i)} aria-label="Remove">
                            ×
                        </button>
                        </li>
                    ))}
                </ul>
            </div>
            <button type="button" className="et-studio-btn et-studio-btn--ghost" onClick={add}>
                + Add field
            </button>
        </section>
    );
}
