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

export default function AgendaList({ agendas, onChange }) {
    const scrollRef = useRef(null);
    const lastCount = useRef((agendas || []).length);

    useEffect(() => {
        const count = (agendas || []).length;
        if (count > lastCount.current && scrollRef.current) {
            scrollRef.current.scrollTo({
                top: scrollRef.current.scrollHeight,
                behavior: 'smooth',
            });
        }
        lastCount.current = count;
    }, [agendas?.length]);

    const rows = Array.isArray(agendas) ? agendas : [];
    const addRow = () => onChange([...rows, { ...EMPTY_ROW }]);
    const update = (i, field, v) => {
        const next = rows.map((r, j) => (j === i ? { ...r, [field]: v } : r));
        onChange(next);
    };
    const remove = (i) => onChange(rows.filter((_, j) => j !== i));

    return (
        <section className="et-studio-section">
            <StudioSectionTitle hint="Keyed goals complete via Analyst when narration finishes the arc (session-scoped).">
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
                                    <div className="et-rel-row__main">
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
                                        <label className="et-rel-field">
                                            <span className="et-studio-field__l">Priority</span>
                                            <CustomSelect
                                                className="et-ms-provider-select et-studio-input--sm"
                                                value={String(row.priority ?? 3)}
                                                onChange={(next) => update(i, 'priority', Number(next) || 3)}
                                                options={PRIORITY_OPTIONS}
                                            />
                                        </label>
                                    </div>
                                    <label className="et-rel-backstory">
                                        <span className="et-studio-field__l">Blocked by</span>
                                        <input
                                            type="text"
                                            className="et-studio-input et-studio-input--sm"
                                            value={row.blocking_condition || ''}
                                            onChange={(e) => update(i, 'blocking_condition', e.target.value)}
                                            placeholder="e.g. needs guild papers"
                                        />
                                    </label>
                                    <div className="et-rel-row__main">
                                        <label className="et-rel-field et-rel-field--grow">
                                            <span className="et-studio-field__l">Key (optional)</span>
                                            <input
                                                type="text"
                                                className="et-studio-input et-studio-input--sm"
                                                value={row.agenda_key || ''}
                                                onChange={(e) => update(i, 'agenda_key', e.target.value)}
                                                placeholder="surpass_yujiro"
                                            />
                                        </label>
                                        <label className="et-rel-field et-rel-field--grow">
                                            <span className="et-studio-field__l">After key</span>
                                            <input
                                                type="text"
                                                className="et-studio-input et-studio-input--sm"
                                                value={row.requires_agenda_key || ''}
                                                onChange={(e) => update(i, 'requires_agenda_key', e.target.value)}
                                                placeholder="prior_arc_key"
                                            />
                                        </label>
                                    </div>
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
