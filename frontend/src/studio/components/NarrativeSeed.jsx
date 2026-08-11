import PrimaryButton from '../../components/ui/PrimaryButton';
import EtInlineSpinner from '../../components/ui/EtInlineSpinner';

export default function NarrativeSeed({
    label,
    value,
    onChange,
    onRunArchitect,
    architectBusy,
    canRunArchitect = true,
    runLabel = 'Run Architect',
    busyLabel = 'Running…',
    placeholder,
    hint,
    blockedHint,
    children,
}) {
    const defaultPlaceholder = 'Paste a lore dump (wiki, notes)…';
    const statusHint = !canRunArchitect
        ? (blockedHint || 'Create the world first, then run Architect.')
        : (hint || null);

    return (
        <section className="et-studio-seed et-studio-section et-studio-section--flush">
            <h3 className="et-studio-h3">{label}</h3>
            {statusHint ? (
                <p className="et-studio-muted et-studio-field__hint">{statusHint}</p>
            ) : null}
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
                className="et-studio-btn et-studio-btn--primary et-studio-btn--architect-run"
                disabled={architectBusy || !canRunArchitect}
                onClick={onRunArchitect}
                aria-busy={architectBusy || undefined}
            >
                {architectBusy ? (
                    <>
                        <EtInlineSpinner />
                        {busyLabel}
                    </>
                ) : (
                    runLabel
                )}
            </PrimaryButton>
            {children}
        </section>
    );
}
