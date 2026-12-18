import CustomSelect from '../../components/ui/CustomSelect';
import StudioHint from './StudioHint';

export function formatWorldLabel(worldId) {
    const w = String(worldId || '').trim();
    if (!w || w === 'standalone') return 'Global Template';
    return w.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Universal editing-context dropdown for Studio editors and modals.
 * value: 'standalone' | world slug
 */
export default function EditingContextSelect({
    value,
    onChange,
    linkedWorlds = [],
    allWorlds = [],
    locked = false,
    disabled = false,
    className = '',
}) {
    const ctx = String(value || 'standalone').trim().toLowerCase() || 'standalone';
    const linked = (linkedWorlds || []).map((w) => String(w || '').trim().toLowerCase()).filter((w) => w && w !== 'standalone');
    const pool = linked.length
        ? linked
        : (allWorlds || []).map((w) => String(w || '').trim().toLowerCase()).filter((w) => w && w !== 'standalone');

    const uniqueWorlds = [...new Set(pool)];
    if (ctx !== 'standalone' && !uniqueWorlds.includes(ctx)) {
        uniqueWorlds.unshift(ctx);
    }

    const options = [
        { value: 'standalone', label: 'Global Template' },
        ...uniqueWorlds.map((w) => ({ value: w, label: formatWorldLabel(w) })),
    ];

    return (
        <div className={['et-studio-field', 'et-editing-context-field', className].filter(Boolean).join(' ')} data-et-tour="studio-editing-context">
            <span className="et-studio-field__l">
                Editing context
                <StudioHint text="The sheet is shared. Gear, vitals, and presence stay with the world." />
                {locked ? (
                    <span className="et-editing-context__lock" title="Opened from world editor">
                        {' '}
                        , locked
                    </span>
                ) : null}
            </span>
            <CustomSelect
                value={ctx}
                onChange={(v) => onChange?.(String(v || 'standalone').trim().toLowerCase() || 'standalone')}
                options={options}
                placeholder="Global Template"
                disabled={locked || disabled}
                searchable={options.length > 4}
                sortOptions
                searchPlaceholder="Search worlds…"
            />
        </div>
    );
}
