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
    const defaultHint = 'Paste your world prose, run Architect, then accept suggestions on the left and save when the right panel looks right';
    const defaultBlockedHint = 'Create the world first using the panel on the right, then run Architect on your prose';

    return (
        <section className="et-studio-seed et-studio-section et-studio-section--flush">
            <h3 className="et-studio-h3">{label}</h3>
            <p className="et-studio-muted et-studio-field__hint">
                {!canRunArchitect ? (blockedHint || defaultBlockedHint) : (hint || defaultHint)}
            </p>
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
                ) : runLabel}
            </PrimaryButton>
            {children}
        </section>
    );
}
