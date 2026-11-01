import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { CaretRight } from '@phosphor-icons/react';
import GhostButton from '../../components/ui/GhostButton';
import EtInlineSpinner from '../../components/ui/EtInlineSpinner';

export const SEED_CHAR_LIMIT = 14000;

export function seedHasFetchableUrls(seed) {
    return /https:\/\/[^\s<>"')\]]+/i.test(String(seed || ''));
}

/**
 * Compact generate-from-notes seed — expands for paste + Generate.
 * https links are fetched into the textarea first so they can be trimmed.
 */
export default function NarrativeSeed({
    generateWhat = 'fields',
    value,
    onChange,
    onRunArchitect,
    architectBusy,
    architectStatus = '',
    canRunArchitect = true,
    runLabel,
    busyLabel = 'Generating…',
    placeholder,
    hint,
    blockedHint,
    defaultOpen = false,
    apiBase = '',
    children,
}) {
    const panelId = useId();
    const hasSeed = Boolean(String(value || '').trim());
    const [open, setOpen] = useState(() => defaultOpen || hasSeed);
    const [fetchBusy, setFetchBusy] = useState(false);
    const [fetchNote, setFetchNote] = useState('');
    const [fetchErr, setFetchErr] = useState('');
    const skipFetchRef = useRef(false);
    const fetchedMaterialRef = useRef('');

    useEffect(() => {
        if (hasSeed || architectBusy || fetchBusy) setOpen(true);
    }, [hasSeed, architectBusy, fetchBusy]);

    const resolvedRunLabel = runLabel || `Generate ${generateWhat}`;
    const defaultPlaceholder = `Paste notes, a wiki page, or an https link to draft the ${generateWhat}…`;
    const statusHint = !canRunArchitect
        ? (blockedHint || `Create the world first, then generate the ${generateWhat}.`)
        : (hint || null);
    const hasUrls = seedHasFetchableUrls(value);
    const charCount = String(value || '').length;
    const overLimit = charCount > SEED_CHAR_LIMIT;
    const busy = architectBusy || fetchBusy;
    const base = String(apiBase || '').replace(/\/$/, '');

    const clipLabel = useMemo(() => {
        const n = charCount.toLocaleString();
        const cap = SEED_CHAR_LIMIT.toLocaleString();
        return overLimit ? `${n} / ${cap} (will clip)` : `${n} / ${cap}`;
    }, [charCount, overLimit]);

    const applyFetchResult = (data) => {
        const next = String(data?.seed ?? '');
        const rows = Array.isArray(data?.fetches) ? data.fetches : [];
        const ok = rows.filter((r) => r?.ok);
        const bad = rows.filter((r) => !r?.ok);
        const blocked = Boolean(data?.blocked) || bad.length > 0;
        if (ok.length && !blocked) {
            skipFetchRef.current = true;
            fetchedMaterialRef.current = next;
            const titles = ok.map((r) => r.title || r.url).filter(Boolean);
            setFetchNote(`Read ${titles.join(', ') || `${ok.length} page(s)`}. Generate turns this into locations, techniques, and characters.`);
        } else {
            skipFetchRef.current = false;
            fetchedMaterialRef.current = '';
            setFetchNote('');
        }
        if (bad.length) {
            setFetchErr(bad.map((r) => r.error || `Could not fetch ${r.url}. Paste the page.`).join(' '));
        } else {
            setFetchErr('');
        }
        return !blocked ? next : '';
    };

    const fetchLinks = async () => {
        if (!base || !hasUrls || busy) return '';
        setFetchBusy(true);
        setFetchErr('');
        setFetchNote('');
        try {
            const res = await fetch(`${base}/api/studio/analyst/seed-fetch`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ seed: value }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                setFetchErr(typeof data.detail === 'string' ? data.detail : 'Could not fetch. Paste the page.');
                return '';
            }
            return applyFetchResult(data);
        } catch (e) {
            setFetchErr(String(e?.message || e) || 'Could not fetch. Paste the page.');
            return '';
        } finally {
            setFetchBusy(false);
        }
    };

    const onGenerate = async () => {
        if (busy || !canRunArchitect) return;
        onRunArchitect?.(String(value || ''));
    };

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
                <span className="et-studio-seed__toggle-title">Generate with AI</span>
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
                        onChange={(e) => {
                            skipFetchRef.current = false;
                            fetchedMaterialRef.current = '';
                            onChange(e.target.value);
                            setFetchNote('');
                            setFetchErr('');
                        }}
                        placeholder={placeholder || defaultPlaceholder}
                        rows={3}
                        spellCheck
                    />
                    <div className="et-studio-seed__meta">
                        <span className={`et-studio-seed__count${overLimit ? ' is-over' : ''}`}>
                            {clipLabel}
                        </span>
                    </div>
                    {fetchNote ? <p className="et-studio-muted et-studio-seed__fetch-ok">{fetchNote}</p> : null}
                    {architectBusy && architectStatus ? (
                        <p className="et-studio-muted et-studio-seed__fetch-ok" aria-live="polite">
                            {architectStatus}
                        </p>
                    ) : null}
                    {fetchErr ? <p className="et-studio-seed__fetch-err">{fetchErr}</p> : null}
                    <div className="et-studio-seed__actions">
                        {hasUrls && base ? (
                            <GhostButton
                                type="button"
                                className="et-studio-btn et-studio-btn--sm"
                                disabled={busy || !canRunArchitect}
                                onClick={() => void fetchLinks()}
                            >
                                {fetchBusy ? (
                                    <>
                                        <EtInlineSpinner />
                                        Fetching…
                                    </>
                                ) : (
                                    'Fetch links'
                                )}
                            </GhostButton>
                        ) : null}
                        <GhostButton
                            type="button"
                            className="et-studio-btn et-studio-btn--sm et-studio-btn--primary et-studio-btn--architect-run"
                            disabled={busy || !canRunArchitect}
                            onClick={() => void onGenerate()}
                            aria-busy={busy || undefined}
                        >
                            {architectBusy || (fetchBusy && hasUrls) ? (
                                <>
                                    <EtInlineSpinner />
                                    {fetchBusy ? 'Fetching…' : busyLabel}
                                </>
                            ) : (
                                resolvedRunLabel
                            )}
                        </GhostButton>
                    </div>
                    {children}
                </div>
            </div>
        </section>
    );
}
