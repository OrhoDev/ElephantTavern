import { useEffect, useId, useState } from 'react';
import { CaretRight } from '@phosphor-icons/react';
import GhostButton from '../../components/ui/GhostButton';
import EtInlineSpinner from '../../components/ui/EtInlineSpinner';

/**
 * Compact generate-from-notes seed — expands for paste + Generate.
 */
export default function NarrativeSeed({
    generateWhat = 'fields',
    value,
    onChange,
    onRunArchitect,
    architectBusy,
    canRunArchitect = true,
    runLabel,
    busyLabel = 'Generating…',
    placeholder,
    hint,
    blockedHint,
    defaultOpen = false,
    children,
}) {
    const panelId = useId();
    const hasSeed = Boolean(String(value || '').trim());
    const [open, setOpen] = useState(() => defaultOpen || hasSeed);

    useEffect(() => {
        if (hasSeed || architectBusy) setOpen(true);
    }, [hasSeed, architectBusy]);

    const resolvedRunLabel = runLabel || `Generate ${generateWhat}`;
    const defaultPlaceholder = `Paste notes or lore to draft the ${generateWhat}…`;
    const statusHint = !canRunArchitect
        ? (blockedHint || `Create the world first, then generate the ${generateWhat}.`)
        : (hint || null);

    return (
        <section className={`et-studio-seed${open ? ' is-open' : ''}`}>
            <button
                type="button"
                className="et-studio-seed__toggle"
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => setOpen((v) => !v)}
            >
                <CaretRight
                    size={12}
                    weight="bold"
                    className={`et-studio-seed__chevron${open ? ' is-open' : ''}`}
                    aria-hidden
                />
                <span className="et-studio-seed__toggle-copy">
                    <span className="et-studio-seed__toggle-title">Generate with AI</span>
                    <span className="et-studio-seed__toggle-hint">
                        {`Fill ${generateWhat} fields from pasted notes`}
                    </span>
                </span>
            </button>

            <div
                id={panelId}
                className="et-studio-seed__body"
                aria-hidden={!open}
            >
                <div className="et-studio-seed__panel">
                    {statusHint ? (
                        <p className="et-studio-muted et-studio-field__hint">{statusHint}</p>
                    ) : null}
                    <textarea
                        className="et-studio-textarea et-studio-textarea--seed"
                        value={value}
                        onChange={(e) => onChange(e.target.value)}
                        placeholder={placeholder || defaultPlaceholder}
                        rows={3}
                        spellCheck
                    />
                    <GhostButton
                        type="button"
                        className="et-studio-btn et-studio-btn--sm et-studio-btn--architect-run"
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
                            resolvedRunLabel
                        )}
                    </GhostButton>
                    {children}
                </div>
            </div>
        </section>
    );
}
