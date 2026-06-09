import GhostButton from '../../components/ui/GhostButton';
import InteractiveItem from '../../components/ui/InteractiveItem';
import CustomSelect from '../../components/ui/CustomSelect';

const SCHEMA_EXAMPLE_ROWS = [
    { name: 'curse_grade', type: 'enum', values: ['Grade 4', 'Grade 2', 'Grade 1', 'Special Grade'] },
    { name: 'clan', type: 'text', values: [] },
];

export default function SchemaEditor({ rows, onChange }) {
    const update = (i, patch) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));
    const add = () => onChange([...rows, { name: '', type: 'text', values: [] }]);
    const loadExample = () => onChange([...SCHEMA_EXAMPLE_ROWS]);

    return (
        <section className="et-studio-section">
            <h3 className="et-studio-h3">Character schema</h3>
            <p className="et-studio-muted et-studio-muted--tight">
                Setting identity for every cast member (grade, clan, rank — lore, not combat math). After you{' '}
                <strong>Save schema</strong>, open a linked character → fill <strong>World fields</strong> → Save.
                Values inject into play prompts when <strong>Lore layer</strong> is on.
            </p>
            <details className="et-studio-schema-example">
                <summary className="et-studio-muted et-studio-schema-example__summary">Example workflow</summary>
                <ol className="et-studio-schema-example__steps">
                    <li>
                        Add <code>curse_grade</code> (enum: Grade 4, Special Grade) and <code>clan</code> (text).
                    </li>
                    <li>Save schema, then open Maki from this world.</li>
                    <li>
                        Set World fields: <em>Curse grade = Special Grade</em>, <em>Clan = Zenin</em>.
                    </li>
                    <li>
                        In play, the narrator sees{' '}
                        <code>**Curse Grade:** Special Grade</code> on that character&apos;s profile.
                    </li>
                </ol>
            </details>
            <div className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <ul className="et-studio-schema-list">
                    {rows.map((row, i) => (
                        <li key={i} className="et-studio-schema-row">
                        <input
                            type="text"
                            className="et-studio-input et-studio-input--sm"
                            placeholder="field_name"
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
                                placeholder="Option A, Option B"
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
            <div className="et-studio-schema-actions">
                <GhostButton type="button" className="et-studio-btn et-studio-btn--ghost" onClick={add}>
                    + Add field
                </GhostButton>
                {!rows.length ? (
                    <GhostButton type="button" className="et-studio-btn et-studio-btn--ghost" onClick={loadExample}>
                        Insert example (curse_grade + clan)
                    </GhostButton>
                ) : null}
            </div>
        </section>
    );
}
