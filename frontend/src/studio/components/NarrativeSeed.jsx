import PrimaryButton from '../../components/ui/PrimaryButton';

export default function NarrativeSeed({
    label,
    value,
    onChange,
    onRunArchitect,
    architectBusy,
    runLabel = 'Run Architect',
    placeholder,
    hint,
    children,
}) {
    const defaultPlaceholder = 'Paste a lore dump (wiki, notes)…';
    const defaultHint = 'Paste full world prose, then Run Architect. Simulation fields fill on the right; lore, schema, techniques, and items appear as suggestions you can accept one at a time. Then Save world.';

    return (
        <section className="et-studio-seed et-studio-section et-studio-section--flush">
            <h3 className="et-studio-h3">{label}</h3>
            <p className="et-studio-muted et-studio-field__hint">{hint || defaultHint}</p>
            <textarea
                className="et-studio-textarea et-studio-textarea--seed"
                value={value}
                onChange={(e) => onChange(e.target.value)}
                placeholder={placeholder || defaultPlaceholder}
                rows={5}
                spellCheck
            />
            <PrimaryButton
                type="button"
                className="et-studio-btn et-studio-btn--primary"
                disabled={architectBusy}
                onClick={onRunArchitect}
            >
                {architectBusy ? 'Architect running…' : runLabel}
            </PrimaryButton>
            {children}
        </section>
    );
}
