import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { TOUR_STEPS, markTourDone } from './tourSteps';
import './productTour.css';

const PAD = 8;
const MEASURE_ATTEMPTS = 20;
const MEASURE_GAP_MS = 50;

function measureTarget(selectorKey, { full = false } = {}) {
    if (!selectorKey) return null;
    const el = document.querySelector(`[data-et-tour="${selectorKey}"]`);
    if (!el) return null;
    try {
        el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    } catch {
        /* ignore */
    }
    const r = el.getBoundingClientRect();
    if (r.width < 2 && r.height < 2) return null;
    const top = Math.max(0, r.top - PAD);
    const left = Math.max(0, r.left - PAD);
    const rawW = r.width + PAD * 2;
    const rawH = r.height + PAD * 2;
    const maxHoleW = full ? rawW : Math.min(rawW, Math.floor(window.innerWidth * 0.92));
    const maxHoleH = full ? rawH : Math.min(rawH, Math.floor(window.innerHeight * 0.45));
    const width = Math.min(window.innerWidth - left, maxHoleW);
    const height = Math.min(window.innerHeight - top, maxHoleH);
    return {
        top,
        left,
        width,
        height,
        midX: left + width / 2,
        midY: top + height / 2,
        bottom: r.bottom,
        right: r.right,
    };
}

/** Stable corner tip so Next/Back stay under the pointer across steps. */
function tooltipStyle() {
    const maxW = Math.min(360, window.innerWidth - 32);
    return {
        position: 'fixed',
        right: 20,
        bottom: 24,
        left: 'auto',
        top: 'auto',
        width: maxW,
        transform: 'none',
    };
}

/**
 * Spotlight tour. Backdrop / → / Enter advance; ← back; Esc skip.
 * Tooltip buttons stay available for Back / Skip / Next.
 */
export default function ProductTour({
    active,
    steps = TOUR_STEPS,
    persistDone = true,
    onNavigate,
    onComplete,
}) {
    const [index, setIndex] = useState(0);
    const [rect, setRect] = useState(null);

    const list = Array.isArray(steps) && steps.length ? steps : TOUR_STEPS;
    const step = list[index] || null;
    const total = list.length;
    const stepId = step?.id;

    const onNavigateRef = useRef(onNavigate);
    onNavigateRef.current = onNavigate;
    const indexRef = useRef(index);
    indexRef.current = index;
    const totalRef = useRef(total);
    totalRef.current = total;

    const refresh = useCallback(() => {
        if (!step?.target) {
            setRect(null);
            return;
        }
        setRect(measureTarget(step.target, step.fullTarget ? { full: true } : {}));
    }, [step]);

    useLayoutEffect(() => {
        if (!active || !step) return undefined;
        let cancelled = false;
        let timer = 0;
        const opts = step.fullTarget ? { full: true } : {};

        const run = async () => {
            if (step.view && typeof onNavigateRef.current === 'function') {
                await onNavigateRef.current(step.view);
            }
            if (cancelled) return;

            const tryMeasure = (attempt = 0) => {
                if (cancelled) return;
                if (!step.target) {
                    setRect(null);
                    return;
                }
                const next = measureTarget(step.target, opts);
                setRect(next);
                if (!next && attempt < MEASURE_ATTEMPTS) {
                    timer = window.setTimeout(() => tryMeasure(attempt + 1), MEASURE_GAP_MS);
                }
            };

            requestAnimationFrame(() => {
                if (cancelled) return;
                requestAnimationFrame(() => tryMeasure(0));
            });
        };

        void run();
        return () => {
            cancelled = true;
            if (timer) window.clearTimeout(timer);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [active, stepId]);

    useEffect(() => {
        if (!active) return undefined;
        const onResize = () => refresh();
        window.addEventListener('resize', onResize);
        window.addEventListener('scroll', onResize, true);
        return () => {
            window.removeEventListener('resize', onResize);
            window.removeEventListener('scroll', onResize, true);
        };
    }, [active, refresh]);

    const finish = useCallback(() => {
        if (persistDone) markTourDone();
        onComplete?.();
    }, [onComplete, persistDone]);

    const next = useCallback(() => {
        if (indexRef.current >= totalRef.current - 1) {
            finish();
            return;
        }
        setIndex((i) => i + 1);
    }, [finish]);

    const back = useCallback(() => {
        setIndex((i) => Math.max(0, i - 1));
    }, []);

    useEffect(() => {
        if (!active) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape') {
                e.preventDefault();
                finish();
                return;
            }
            if (e.key === 'ArrowRight' || e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                next();
                return;
            }
            if (e.key === 'ArrowLeft' || e.key === 'Backspace') {
                e.preventDefault();
                back();
            }
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [active, finish, next, back]);

    if (!active || !step) return null;

    const hole = rect;
    const tip = tooltipStyle();

    const onBackdropClick = (e) => {
        // Clicks on the tooltip (and its buttons) must not advance.
        if (e.target.closest?.('.et-tour__tooltip')) return;
        next();
    };

    return (
        <div
            className="et-tour"
            role="dialog"
            aria-modal="true"
            aria-labelledby="et-tour-title"
            onClick={onBackdropClick}
        >
            <svg className="et-tour__mask" width="100%" height="100%">
                <defs>
                    <mask id="et-tour-hole-mask">
                        <rect x="0" y="0" width="100%" height="100%" fill="white" />
                        {hole ? (
                            <rect
                                x={hole.left}
                                y={hole.top}
                                width={hole.width}
                                height={hole.height}
                                rx="10"
                                fill="black"
                            />
                        ) : null}
                    </mask>
                </defs>
                <rect
                    x="0"
                    y="0"
                    width="100%"
                    height="100%"
                    fill="rgba(0,0,0,0.72)"
                    mask="url(#et-tour-hole-mask)"
                />
            </svg>

            {hole ? (
                <div
                    className="et-tour__ring"
                    style={{
                        top: hole.top,
                        left: hole.left,
                        width: hole.width,
                        height: hole.height,
                    }}
                />
            ) : null}

            <div
                className="et-tour__tooltip"
                style={tip}
                onClick={(e) => e.stopPropagation()}
            >
                <p className="et-tour__step">
                    {index + 1} / {total}
                </p>
                <h2 id="et-tour-title" className="et-tour__title">
                    {step.title}
                </h2>
                <p className="et-tour__body">{step.body}</p>
                <div className="et-tour__actions">
                    <GhostButton type="button" className="et-tour__skip" onClick={finish}>
                        Skip
                    </GhostButton>
                    <div className="et-tour__nav">
                        {index > 0 ? (
                            <GhostButton type="button" onClick={back}>
                                Back
                            </GhostButton>
                        ) : null}
                        <PrimaryButton type="button" className="setup-btn" onClick={next}>
                            {index >= total - 1 ? 'Done' : 'Next'}
                        </PrimaryButton>
                    </div>
                </div>
            </div>
        </div>
    );
}
