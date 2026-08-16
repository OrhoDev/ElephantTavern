import { useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import { Icons } from '../../components/ui/Icons';
import StudioPanelGroup from './StudioPanelGroup';

function emptyRow(clientId) {
    return { _clientId: clientId, title: '', scenario: '' };
}

function rowKey(row, index) {
    return String(row?._clientId || `scenario-${index}`);
}

export default function ScenariosEditor({ scenarios, onChange }) {
    const nextClientId = useRef(0);

    const addRow = () => {
        nextClientId.current += 1;
        onChange([...(scenarios || []), emptyRow(`scenario-${nextClientId.current}`)]);
    };
    const update = (i, field, value) => {
        const next = (scenarios || []).map((row, j) => (j === i ? { ...row, [field]: value } : row));
        onChange(next);
    };
    const remove = (i) => onChange((scenarios || []).filter((_, j) => j !== i));

    return (
        <StudioPanelGroup
            title="Scenarios"
            hint="Opening presets. Players pick one when they start."
            defaultOpen={false}
            trail={scenarios?.length ? String(scenarios.length) : null}
        >
            {(scenarios || []).length === 0 ? (
                <p className="et-studio-muted">None yet</p>
            ) : (
                <ul className="et-studio-stack">
                    {(scenarios || []).map((row, i) => (
                        <li key={rowKey(row, i)} className="et-studio-stack__item">
                            <div className="et-studio-stack__fields">
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l">Title</span>
                                    <input
                                        type="text"
                                        className="et-studio-input"
                                        value={row.title || ''}
                                        onChange={(e) => update(i, 'title', e.target.value)}
                                        placeholder="Morning at home"
                                    />
                                </label>
                                <label className="et-studio-field">
                                    <span className="et-studio-field__l" title="What is happening at session start">Opening</span>
                                    <textarea
                                        className="et-studio-textarea"
                                        rows={3}
                                        value={row.scenario || ''}
                                        onChange={(e) => update(i, 'scenario', e.target.value)}
                                        placeholder="They are packing to leave."
                                    />
                                </label>
                            </div>
                            <GhostButton
                                type="button"
                                className="et-icon-action et-icon-action--remove"
                                onClick={() => remove(i)}
                                title="Remove scenario"
                                aria-label="Remove scenario"
                            >
                                <Icons.Trash aria-hidden />
                            </GhostButton>
                        </li>
                    ))}
                </ul>
            )}

            <GhostButton type="button" className="et-studio-btn et-studio-btn--sm" onClick={addRow}>
                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
                Add scenario
            </GhostButton>
        </StudioPanelGroup>
    );
}
