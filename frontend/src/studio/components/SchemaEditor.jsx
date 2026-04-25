import GhostButton from '../../components/ui/GhostButton';
import InteractiveItem from '../../components/ui/InteractiveItem';
import CustomSelect from '../../components/ui/CustomSelect';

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
                            value={row.name}
                            onChange={(e) => update(i, { name: e.target.value })}
                        />
                        <CustomSelect
                            className="et-studio-input--sm"
                            value={row.type || 'text'}
                            onChange={(v) => update(i, { type: v })}
                            options={[
                                { label: 'text', value: 'text' },
                                { label: 'number', value: 'number' },
                                { label: 'enum', value: 'enum' },
                                { label: 'list', value: 'list' },
                            ]}
                        />
                        {(row.type || 'text') === 'enum' ? (
                            <input
                                type="text"
                                className="et-studio-input et-studio-input--grow"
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
                        <InteractiveItem type="button" className="et-studio-icon-btn" onClick={() => remove(i)}>
                            ×
                        </InteractiveItem>
                        </li>
                    ))}
                </ul>
            </div>
            <GhostButton type="button" className="et-studio-btn et-studio-btn--ghost" onClick={add}>
                + Add field
            </GhostButton>
        </section>
    );
}
