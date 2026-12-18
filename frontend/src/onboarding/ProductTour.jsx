import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import GhostButton from '../components/ui/GhostButton';
import PrimaryButton from '../components/ui/PrimaryButton';
import { useNarrowLayout } from '../hooks/useNarrowLayout';
import { TOUR_STEPS, markTourDone, markChatTourDone } from './tourSteps';
import './productTour.css';

const PAD_TIGHT = 3;
const PAD_FULL = 6;
const MEASURE_ATTEMPTS = 20;
const MEASURE_GAP_MS = 50;

function padBox(r, full) {
    const pad = full ? PAD_FULL : PAD_TIGHT;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const top = Math.max(pad, Math.min(r.top - pad, vh - pad * 2));
    const left = Math.max(pad, Math.min(r.left - pad, vw - pad * 2));
    const rawW = r.width + pad * 2;
    const rawH = r.height + pad * 2;
    // Prefer the real element size. Soft caps only for huge targets without fullTarget.
    const softMaxW = full ? vw : Math.floor(vw * 0.94);
    const softMaxH = full ? vh : Math.floor(vh * 0.88);
    const width = Math.max(24, Math.min(rawW, softMaxW, vw - left - pad));
    const height = Math.max(24, Math.min(rawH, softMaxH, vh - top - pad));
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

function measureTarget(selectorKey, { full = false } = {}) {
    if (!selectorKey) return null;
    const nodes = [...document.querySelectorAll(`[data-et-tour="${selectorKey}"]`)];
    if (!nodes.length) return null;
    const visible = () => nodes
        .map((el) => el.getBoundingClientRect())
        .filter((rect) => rect.width >= 2 && rect.height >= 2);
    if (!visible().length) return null;
    try {
        // Tall panels (API keys): pin to the top so the hole can use the viewport.
        // Smaller chrome targets stay centered.
        nodes[0].scrollIntoView({ block: full ? 'start' : 'center', inline: 'nearest' });
    } catch {
        /* ignore */
    }
    const parts = visible();
    if (!parts.length) return null;
    const union = {
        top: Math.min(...parts.map((rect) => rect.top)),
        left: Math.min(...parts.map((rect) => rect.left)),
        right: Math.max(...parts.map((rect) => rect.right)),
        bottom: Math.max(...parts.map((rect) => rect.bottom)),
    };
    union.width = union.right - union.left;
    union.height = union.bottom - union.top;
    const sumArea = parts.reduce((sum, rect) => sum + rect.width * rect.height, 0);
    const unionArea = union.width * union.height;
    // Tiny controls (the Studio + chips) and targets on opposite sides of the
    // screen (the chat rails) each get their own hole. A union would fill the
    // empty space between them. Adjacent panels still merge into one frame.
    const chips = parts.length > 1 && parts.every((rect) => rect.width <= 64 && rect.height <= 64);
    const scattered = parts.length > 1 && unionArea > sumArea * 1.8;
    const boxes = chips || scattered ? parts : [union];
    const padded = boxes.map((rect) => padBox(rect, full)).filter((rect) => rect.width >= 2 && rect.height >= 2);
    return padded.length ? padded : null;
}

/** Stable corner tip so Next/Back stay under the pointer across steps. */
function tooltipStyle(narrow) {
    if (narrow) {
        return {
            position: 'fixed',
            right: 12,
            // The tab bar owns the bottom of a phone screen, and its height already
            // carries the safe-area inset.
            bottom: 'calc(var(--et-tabbar-h, 24px) + 10px)',
            left: 'auto',
            top: 'auto',
            width: Math.min(330, window.innerWidth - 24),
            transform: 'none',
        };
    }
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
 * Welcome step uses Set up / Skip buttons (no tap-outside advance).
 * Tooltip buttons stay available for Back / Skip / Next.
 * On a phone there is no Next button after welcome: any tap outside Back / Skip advances.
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
    const narrow = useNarrowLayout();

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
        const timers = [];
        const later = (fn, ms) => {
            const id = window.setTimeout(fn, ms);
            timers.push(id);
            return id;
        };
        const opts = step.fullTarget ? { full: true } : {};
        const drawerFocus = Boolean(step.playFocus && step.playFocus !== 'none');
        const remountFocus = Boolean(step.studioFocus || step.openTarget || drawerFocus);

        const run = async () => {
            // Drop the previous hole before a view/tab/drawer switch so we do not
            // spotlight leftover chrome while the next target mounts.
            if (remountFocus) setRect(null);
            if (step.view && typeof onNavigateRef.current === 'function') {
                await onNavigateRef.current(step.view, step);
            }
            if (cancelled) return;

            // Give Studio openTarget / section switches a beat to mount anchors.
            const startDelay = remountFocus ? 80 : 0;

            const tryMeasure = (attempt = 0) => {
                if (cancelled) return;
                if (!step.target) {
                    setRect(null);
                    return;
                }
                const next = measureTarget(step.target, opts);
                setRect(next);
                if (!next && attempt < MEASURE_ATTEMPTS) {
                    later(() => tryMeasure(attempt + 1), MEASURE_GAP_MS);
                } else if (next && remountFocus) {
                    later(() => {
                        if (cancelled) return;
                        setRect(measureTarget(step.target, opts));
                    }, drawerFocus ? 320 : 120);
                    if (drawerFocus) {
                        later(() => {
                            if (cancelled) return;
                            setRect(measureTarget(step.target, opts));
                        }, 520);
                    }
                }
            };

            const kick = () => {
                requestAnimationFrame(() => {
                    if (cancelled) return;
                    requestAnimationFrame(() => tryMeasure(0));
                });
            };

            if (startDelay) {
                later(kick, startDelay);
            } else {
                kick();
            }
        };

        void run();
        return () => {
            cancelled = true;
            timers.forEach((id) => window.clearTimeout(id));
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [active, stepId]);

    useEffect(() => {
        if (!active || !step?.target) return undefined;
        let cancelled = false;
        let timer = 0;
        const attach = (attempt = 0) => {
            if (cancelled) return;
            const nodes = [...document.querySelectorAll(`[data-et-tour="${step.target}"]`)];
            if (!nodes.length) {
                if (attempt < MEASURE_ATTEMPTS) {
                    timer = window.setTimeout(() => attach(attempt + 1), MEASURE_GAP_MS);
                }
                return;
            }
            nodes.forEach((el) => el.classList.add('et-tour-target'));
            requestAnimationFrame(() => {
                if (!cancelled) refresh();
            });
        };
        attach();
        return () => {
            cancelled = true;
            if (timer) window.clearTimeout(timer);
            document.querySelectorAll('.et-tour-target').forEach((node) => {
                node.classList.remove('et-tour-target');
            });
        };
    }, [active, stepId, step?.target, refresh]);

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
        if (persistDone === true || persistDone === 'product') markTourDone();
        if (persistDone === 'chat') markChatTourDone();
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

    const choiceWelcome = Boolean(step?.choiceWelcome);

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

    const holes = Array.isArray(rect) ? rect : [];
    const tip = tooltipStyle(narrow);
    const tapAdvance = narrow && !choiceWelcome;

    const onSurfaceClick = (e) => {
        if (choiceWelcome) return;
        // Back / Skip ran their own handler; advancing on the same tap would undo it.
        if (e.target.closest?.('button')) return;
        // A phone has no Next button, so the card itself advances too.
        if (!narrow && e.target.closest?.('.et-tour__tooltip')) return;
        next();
    };

    return (
        <div
            className="et-tour"
            role="dialog"
            aria-modal="true"
            aria-labelledby="et-tour-title"
            onClick={onSurfaceClick}
        >
            <svg className="et-tour__mask" width="100%" height="100%">
                <defs>
                    <mask id="et-tour-hole-mask">
                        <rect x="0" y="0" width="100%" height="100%" fill="white" />
                        {holes.map((hole, i) => (
                            <rect
                                key={i}
                                x={hole.left}
                                y={hole.top}
                                width={hole.width}
                                height={hole.height}
                                rx="8"
                                fill="black"
                            />
                        ))}
                    </mask>
                </defs>
                <rect
                    x="0"
                    y="0"
                    width="100%"
                    height="100%"
                    fill="rgba(0,0,0,0.78)"
                    mask="url(#et-tour-hole-mask)"
                />
            </svg>

            {holes.map((hole, i) => (
                <div
                    key={i}
                    className={`et-tour__ring${step.fullTarget && holes.length === 1 ? ' et-tour__ring--focus' : ''}`}
                    style={{
                        top: hole.top,
                        left: hole.left,
                        width: hole.width,
                        height: hole.height,
                    }}
                />
            ))}

            <div
                className={`et-tour__tooltip${tapAdvance ? ' et-tour__tooltip--tap' : ''}${choiceWelcome ? ' et-tour__tooltip--welcome' : ''}`}
                style={tip}
            >
                <p className="et-tour__step">
                    {index + 1} / {total}
                </p>
                <h2 id="et-tour-title" className="et-tour__title">
                    {step.title}
                </h2>
                <p className="et-tour__body">{step.body}</p>
                {choiceWelcome ? (
                    <div className="et-tour__welcome">
                        <button type="button" className="et-tour__welcome-go" onClick={next}>
                            <span className="et-tour__welcome-go-label">Continue</span>
                            <span className="et-tour__welcome-go-hint">Takes a minute</span>
                        </button>
                        <button type="button" className="et-tour__welcome-skip" onClick={finish}>
                            Skip
                        </button>
                    </div>
                ) : (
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
                        {tapAdvance ? (
                            <span className="et-tour__tap-hint">
                                {index >= total - 1 ? 'Tap to finish' : 'Tap to continue'}
                            </span>
                        ) : (
                            <PrimaryButton
                                type="button"
                                className="setup-btn"
                                onClick={next}
                            >
                                {index >= total - 1 ? 'Done' : 'Next'}
                            </PrimaryButton>
                        )}
                    </div>
                </div>
                )}
            </div>
        </div>
    );
}
