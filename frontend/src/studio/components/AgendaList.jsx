import { useEffect, useRef } from 'react';
import GhostButton from '../../components/ui/GhostButton';
import CustomSelect from '../../components/ui/CustomSelect';
import { EtRow, EtRowItem, EtRowList } from '../../components/ui/EtRow';
import { Icons } from '../../components/ui/Icons';
import { StudioSectionTitle } from './StudioHint';

const PRIORITY_OPTIONS = [
    { value: '1', label: '1, background' },
    { value: '2', label: '2, low' },
    { value: '3', label: '3, normal' },
    { value: '4', label: '4, high' },
    { value: '5', label: '5, urgent' },
];

const EMPTY_ROW = {
    goal: '',
    priority: 3,
    blocking_condition: '',
    agenda_key: '',
    requires_agenda_key: '',
};

function slugifyGoalKey(text, index, rows) {
    const base = String(text || '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .replace(/^_+|_+$/g, '')
        .slice(0, 32) || `goal_${index + 1}`;
    const used = new Set(
        (rows || [])
            .map((r, j) => (j === index ? '' : String(r?.agenda_key || '').trim()))
            .filter(Boolean),
    );
    if (!used.has(base)) return base;
    let n = 2;
    while (used.has(`${base}_${n}`)) n += 1;
    return `${base}_${n}`;
}

export default function AgendaList({ agendas, onChange }) {
    const scrollRef = useRef(null);
    const scrollOnGrow = useRef(false);

    useEffect(() => {
        if (!scrollOnGrow.current || !scrollRef.current) {
            scrollOnGrow.current = false;
            return;
        }
        scrollOnGrow.current = false;
        scrollRef.current.scrollTo({
            top: scrollRef.current.scrollHeight,
            behavior: 'smooth',
        });
    }, [agendas?.length]);

    const rows = Array.isArray(agendas) ? agendas : [];
    const addRow = () => {
        scrollOnGrow.current = true;
        onChange([...rows, { ...EMPTY_ROW }]);
    };
    const update = (i, field, v) => {
        const next = rows.map((r, j) => {
            if (j !== i) return r;
            const updated = { ...r, [field]: v };
            if (field === 'goal' && !String(updated.agenda_key || '').trim() && String(v || '').trim()) {
                updated.agenda_key = slugifyGoalKey(v, i, rows);
            }
            return updated;
        });
        onChange(next);
    };
    const setPrerequisite = (i, targetIndexStr) => {
        if (!targetIndexStr) {
            update(i, 'requires_agenda_key', '');
            return;
        }
        const targetIdx = Number(targetIndexStr);
        const targetRow = rows[targetIdx];
        if (!targetRow) return;
        const targetKey = String(targetRow.agenda_key || '').trim() || slugifyGoalKey(targetRow.goal, targetIdx, rows);
        const next = rows.map((r, j) => {
            if (j === targetIdx && !String(r.agenda_key || '').trim()) {
                return { ...r, agenda_key: targetKey };
            }
            if (j === i) {
                return { ...r, requires_agenda_key: targetKey };
            }
            return r;
        });
        onChange(next);
    };
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <StudioSectionTitle mark="Optional" hint="Keyed goals complete via Analyst when narration finishes the arc (session-scoped).">
                Goals
            </StudioSectionTitle>

            <div ref={scrollRef} className="et-studio-nav-scroll et-studio-nav-scroll--in-pane">
                <EtRowList>
                    {rows.map((row, i) => (
                        <EtRowItem key={i}>
                            <EtRow
                                className="et-row--relationship et-row--flush"
                                actions={(
                                    <GhostButton
                                        type="button"
                                        className="et-icon-action et-icon-action--remove"
                                        onClick={() => remove(i)}
                                        title="Remove goal"
                                        aria-label="Remove goal"
                                    >
                                        <Icons.Trash aria-hidden />
                                    </GhostButton>
                                )}
                            >
                                <div className="et-rel-row">
                                    <div className="et-agenda-pair">
                                        <label className="et-rel-field et-rel-field--grow">
                                            <span className="et-studio-field__l">Goal</span>
                                            <input
                                                type="text"
                                                className="et-studio-input et-studio-input--sm"
                                                value={row.goal || ''}
                                                onChange={(e) => update(i, 'goal', e.target.value)}
                                                placeholder="Pay off the Guild toll before sundown"
                                            />
                                        </label>
                                        <label className="et-rel-field et-agenda-priority">
                                            <span className="et-studio-field__l">Priority</span>
                                            <CustomSelect
                                                value={String(row.priority ?? 3)}
                                                onChange={(next) => update(i, 'priority', Number(next) || 3)}
                                                options={PRIORITY_OPTIONS}
                                            />
                                        </label>
                                    </div>
                                    <label className="et-rel-backstory">
                                        <span className="et-studio-field__l" title="Optional condition that blocks this goal until resolved in play.">Blocked until (condition)</span>
                                        <input
                                            type="text"
                                            className="et-studio-input et-studio-input--sm"
                                            value={row.blocking_condition || ''}
                                            onChange={(e) => update(i, 'blocking_condition', e.target.value)}
                                            placeholder="Optional: e.g. needs Guild papers or truce"
                                        />
                                    </label>
                                    <label className="et-rel-backstory">
                                        <span className="et-studio-field__l" title="Prerequisite goal that must finish before this goal becomes active.">Unlocks after</span>
                                        <CustomSelect
                                            value={(() => {
                                                const req = String(row.requires_agenda_key || '').trim();
                                                if (!req) return '';
                                                const idx = rows.findIndex((other, j) => j !== i && String(other.agenda_key || '').trim() === req);
                                                return idx >= 0 ? String(idx) : '';
                                            })()}
                                            onChange={(next) => setPrerequisite(i, next)}
                                            options={[
                                                { value: '', label: 'None (active immediately)' },
                                                ...rows
                                                    .map((other, j) => ({ other, j }))
                                                    .filter(({ other, j }) => j !== i && String(other.goal || '').trim())
                                                    .map(({ other, j }) => {
                                                        const text = String(other.goal || '').trim();
                                                        return {
                                                            value: String(j),
                                                            label: text.length > 60 ? `${text.slice(0, 57)}…` : text,
                                                        };
                                                    }),
                                            ]}
                                            placeholder="None (active immediately)"
                                        />
                                    </label>
                                </div>
                            </EtRow>
                        </EtRowItem>
                    ))}
                </EtRowList>
            </div>
            <GhostButton
                type="button"
                className="et-studio-add-rel-btn et-btn--ghost et-btn--block et-btn--icon"
                onClick={addRow}
                title="Add goal"
                aria-label="Add goal"
            >
                <Icons.Plus className="et-studio-chip__icon" aria-hidden />
            </GhostButton>
        </section>
    );
}
