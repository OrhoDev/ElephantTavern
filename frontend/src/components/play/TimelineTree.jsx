import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
    ArrowClockwise,
    CornersOut,
    GitBranch,
    MagnifyingGlassMinus,
    MagnifyingGlassPlus,
} from '@phosphor-icons/react';
import GhostButton from '../ui/GhostButton';
import PrimaryButton from '../ui/PrimaryButton';
import ProseColored from '../ProseColored';
import { findCharacterByName } from '../CharacterHoverTip';
import { API_BASE } from '../../utils/apiBase';
import { describeApiError, errorFromResponseBody } from '../../utils/apiError';
import { loadShowChatPortraits } from '../../utils/chatCardPortraits';
import { usePlayPreferences } from '../../context/PlayPreferencesProvider';
import { useNarrowLayout } from '../../hooks/useNarrowLayout';
import { resolvePortraitUrl, withChatAvatarSize, buildWorldCoverChatUrl } from '../../utils/portraitUrl';
import { isCharacterDmSession } from '../../utils/streamNarration';
import {
    characterMatchesUserToken,
    isPlayerCharacter,
    resolveUserDisplayName,
} from '../../utils/userDisplayName';
import { clipPreview, layoutBranchTimeline } from '../../utils/timelineTree';

const ZOOM_MIN = 0.34;
const ZOOM_MAX = 1.7;
const TREE_LOAD_ERROR = 'Could not load the timeline.';
const EMPTY_FOREST = { nodes: [], edges: [], root: '' };

function clampZoom(z) {
    return Number(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z)).toFixed(2));
}

function beadKindLabel(bead) {
    if (bead.kind === 'start') return 'Beginning';
    if (bead.kind === 'fork') return 'Fork';
    if (bead.kind === 'end' || bead.isLatest) return 'Latest';
    return 'Turn';
}

function laneStyle(color, extra) {
    return { '--lane-fg': color || 'var(--text-muted)', ...extra };
}

function speakerInitials(name) {
    return String(name || '?')
        .split(/\s+/)
        .map((word) => word[0])
        .join('')
        .slice(0, 2)
        .toUpperCase() || '?';
}

function TinySpeakerAvatar({ name, url = '', world = false }) {
    const [imgState, setImgState] = useState('idle');
    useEffect(() => {
        setImgState('idle');
    }, [url]);
    if (url && imgState !== 'error') {
        return (
            <img
                key={url}
                src={url}
                alt=""
                className={world ? 'rt-portrait-img rt-portrait-img--world' : 'rt-portrait-img'}
                decoding="async"
                onLoad={() => setImgState('loaded')}
                onError={() => setImgState((prev) => (prev === 'loaded' ? prev : 'error'))}
            />
        );
    }
    return (
        <span className={world ? 'rt-portrait-fallback rt-portrait-fallback--world' : 'rt-portrait-fallback'}>
            {speakerInitials(name)}
        </span>
    );
}

function InspectMiniMsg({
    role,
    name,
    url = '',
    world = false,
    text,
    markers,
    showPortrait = true,
}) {
    return (
        <div className={`rt-play-msg rt-play-msg--${role} et-tl-msg${showPortrait ? '' : ' rt-play-msg--no-avatar'}`}>
            {showPortrait ? (
                <div className="rt-play-msg__avatar" aria-hidden>
                    <TinySpeakerAvatar name={name} url={url} world={world} />
                </div>
            ) : null}
            <div className="rt-play-msg__main">
                <div className="rt-play-msg__head">
                    <div className="rt-play-msg__name">{name}</div>
                </div>
                <div className={`rt-play-msg__bubble rt-play-msg__bubble--${role}`}>
                    <div className="et-tl-msg__prose">
                        <ProseColored text={text} markers={markers} />
                    </div>
                </div>
            </div>
        </div>
    );
}

export default function TimelineTree({
    sessionId,
    loadSession,
    onRewindTurn,
    onBranchTurn,
    refreshKey = 0,
    className = '',
    characters = [],
    userChar = '',
    userCharLabel = '',
    worldName = '',
    chatMode = '',
    personaId = '',
    targetCharacterId = '',
}) {
    const narrow = useNarrowLayout();
    const { proseMarkers } = usePlayPreferences();
    const scrollerRef = useRef(null);
    const dragRef = useRef(null);
    const zoomRef = useRef(1);
    const layoutPadLRef = useRef(168);
    const zoomAnchorRef = useRef(null);
    const pendingZoomRef = useRef(null);
    const scrollToLatestRef = useRef(false);
    const loadGenRef = useRef(0);
    const svgId = useId().replace(/:/g, '');
    const [forest, setForest] = useState(EMPTY_FOREST);
    const [loadError, setLoadError] = useState('');
    const [zoom, setZoom] = useState(1);
    const [selectedKey, setSelectedKey] = useState('');
    const [stageH, setStageH] = useState(520);
    zoomRef.current = zoom;

    const showPortraits = loadShowChatPortraits();
    const userCharName = resolveUserDisplayName(userChar, characters, userCharLabel);
    const isCharacterDm = isCharacterDmSession(chatMode, worldName);
    const isOmniscientWorldPlay =
        !isCharacterDm && String(worldName || '').trim().toLowerCase() !== 'standalone';

    const portraitMap = useMemo(() => {
        const map = {};
        for (const character of characters || []) {
            const raw = character?.portrait;
            if (!raw) continue;
            const url = resolvePortraitUrl(raw, API_BASE, worldName);
            if (!url) continue;
            const sized = withChatAvatarSize(url) || url;
            const nm = String(character.name || '').trim().toLowerCase();
            if (nm) {
                map[nm] = sized;
                const first = nm.split(/\s+/).filter(Boolean)[0];
                if (first && first.length >= 2 && first !== nm) map[first] = sized;
            }
            const rid = String(character.character_id || '').trim().toLowerCase();
            if (rid) map[rid] = sized;
        }
        return map;
    }, [characters, worldName]);

    const portraitUrlForName = useCallback((speaker) => {
        const label = String(speaker || '').trim();
        if (!label) return '';
        const fromMap = portraitMap[label.toLowerCase()];
        if (fromMap) return fromMap;
        const character = findCharacterByName(characters, speaker);
        const raw = character?.portrait;
        if (!raw) return '';
        const url = resolvePortraitUrl(raw, API_BASE, worldName);
        return url && String(url).trim() ? withChatAvatarSize(url) : '';
    }, [portraitMap, characters, worldName]);

    const worldPortraitUrl = useMemo(
        () => buildWorldCoverChatUrl(API_BASE, worldName),
        [worldName],
    );

    const soleNpcName = useMemo(() => {
        if (!isCharacterDm) return '';
        const rows = characters || [];
        const dmTargetId = String(targetCharacterId || '').trim().toLowerCase();
        if (dmTargetId) {
            const target = rows.find((character) => characterMatchesUserToken(character, dmTargetId));
            if (target?.name) return String(target.name).trim();
        }
        const npc = rows.find((character) => !isPlayerCharacter(character, { userToken: userChar, personaId }));
        return npc?.name ? String(npc.name).trim() : '';
    }, [characters, userChar, personaId, isCharacterDm, targetCharacterId]);

    const aiInspect = useMemo(() => {
        if (isOmniscientWorldPlay) {
            return {
                name: 'Narrator',
                url: worldPortraitUrl,
                world: true,
            };
        }
        const name = soleNpcName || String(worldName || '').trim() || 'Narrator';
        const npcUrl = portraitUrlForName(name);
        return {
            name,
            url: npcUrl || worldPortraitUrl,
            world: !npcUrl,
        };
    }, [isOmniscientWorldPlay, worldPortraitUrl, soleNpcName, worldName, portraitUrlForName]);

    const loadTree = useCallback(async () => {
        if (!sessionId) return;
        const gen = ++loadGenRef.current;
        const failTree = (message) => {
            if (gen !== loadGenRef.current) return;
            setLoadError(message || TREE_LOAD_ERROR);
            setSelectedKey('');
            setForest({ nodes: [], edges: [], root: '' });
        };
        try {
            const res = await fetch(`${API_BASE}/api/session/tree?session_id=${encodeURIComponent(sessionId)}`);
            let data = null;
            try {
                data = await res.json();
            } catch {
                data = null;
            }
            if (gen !== loadGenRef.current) return;
            if (!res.ok || !data || typeof data !== 'object' || Array.isArray(data)) {
                failTree(!res.ok
                    ? (errorFromResponseBody(data, res.status) || TREE_LOAD_ERROR)
                    : TREE_LOAD_ERROR);
                return;
            }
            setLoadError('');
            setForest({
                nodes: Array.isArray(data.nodes) ? data.nodes : [],
                edges: Array.isArray(data.edges) ? data.edges : [],
                root: data.root || '',
            });
        } catch (err) {
            failTree(describeApiError(err, TREE_LOAD_ERROR));
        }
    }, [sessionId]);

    useEffect(() => {
        loadTree();
    }, [loadTree, refreshKey]);

    useLayoutEffect(() => {
        const el = scrollerRef.current;
        if (!el || typeof ResizeObserver === 'undefined') return undefined;
        const sync = () => {
            const h = Math.round(el.clientHeight);
            if (h > 0) setStageH(h);
        };
        const ro = new ResizeObserver(sync);
        ro.observe(el);
        sync();
        return () => ro.disconnect();
    }, [forest.nodes.length]);

    const layout = useMemo(
        () => layoutBranchTimeline(forest.nodes, forest.edges, {
            beadGapX: (narrow ? 72 : 88) * zoom,
            laneGapY: narrow ? 208 : 228,
            minHeight: stageH,
        }),
        [forest.nodes, forest.edges, zoom, narrow, stageH],
    );
    layoutPadLRef.current = layout.padL;

    const selected = useMemo(() => {
        if (loadError) return null;
        return layout.beads.find((b) => b.key === selectedKey)
            || layout.beads.find((b) => b.isActiveSession && b.isLatest)
            || layout.beads[layout.beads.length - 1]
            || null;
    }, [layout.beads, selectedKey, loadError]);

    useEffect(() => {
        if (loadError) {
            if (selectedKey) setSelectedKey('');
            return;
        }
        if (selectedKey && layout.beads.some((b) => b.key === selectedKey)) return;
        const fallback = layout.beads.find((b) => b.isActiveSession && b.isLatest)
            || layout.beads[layout.beads.length - 1];
        if (fallback) setSelectedKey(fallback.key);
    }, [layout.beads, selectedKey, loadError]);

    const applyZoom = useCallback((next, pointer) => {
        const oldZoom = zoomRef.current;
        const z = clampZoom(next);
        if (Math.abs(z - oldZoom) < 0.001) return;
        const el = scrollerRef.current;
        if (el) {
            const rect = el.getBoundingClientRect();
            const vx = pointer && Number.isFinite(pointer.clientX)
                ? pointer.clientX - rect.left
                : el.clientWidth * 0.5;
            zoomAnchorRef.current = {
                oldZoom,
                mx: el.scrollLeft + vx,
                vx,
                padL: layoutPadLRef.current,
                st: el.scrollTop,
            };
        }
        pendingZoomRef.current = z;
        setZoom(z);
    }, []);

    const fittedFor = useRef('');
    useLayoutEffect(() => {
        const el = scrollerRef.current;
        if (!el || !layout.beads.length) return;
        const token = `${forest.root}:${layout.maxTurn}:${Math.round(el.clientWidth)}`;
        if (fittedFor.current === token) return;
        const span = Math.max(1, layout.maxTurn - layout.minTurn);
        const inner = Math.max(120, el.clientWidth - layout.padL - 72);
        const next = clampZoom(inner / (span * (narrow ? 72 : 88)));
        fittedFor.current = token;
        zoomAnchorRef.current = null;
        scrollToLatestRef.current = true;
        if (Math.abs(next - zoom) < 0.001) return;
        pendingZoomRef.current = next;
        setZoom(next);
    }, [forest.root, layout.beads.length, layout.maxTurn, layout.minTurn, layout.padL, narrow, zoom]);

    useLayoutEffect(() => {
        const el = scrollerRef.current;
        if (!el || !layout.beads.length) return;
        if (pendingZoomRef.current != null && Math.abs(pendingZoomRef.current - zoom) > 0.001) return;
        pendingZoomRef.current = null;

        const anchor = zoomAnchorRef.current;
        if (anchor) {
            zoomAnchorRef.current = null;
            scrollToLatestRef.current = false;
            const ratio = zoom / anchor.oldZoom;
            if (Number.isFinite(ratio) && ratio > 0) {
                const newX = anchor.padL + (anchor.mx - anchor.padL) * ratio;
                el.scrollLeft = Math.max(0, newX - anchor.vx);
                el.scrollTop = anchor.st;
            }
            return;
        }

        if (!scrollToLatestRef.current) return;
        scrollToLatestRef.current = false;
        const target = layout.beads.find((b) => b.isActiveSession && b.isLatest)
            || layout.beads[layout.beads.length - 1];
        if (!target) return;
        const overflow = layout.width - el.clientWidth;
        el.scrollTo({
            left: overflow > 24 ? Math.max(0, target.x - el.clientWidth * 0.72) : 0,
            top: Math.max(0, target.y - el.clientHeight * 0.5),
            behavior: 'auto',
        });
    }, [zoom, layout]);

    useEffect(() => {
        const el = scrollerRef.current;
        if (!el) return undefined;
        const onWheel = (event) => {
            if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
            event.preventDefault();
            const factor = Math.exp(-event.deltaY * 0.0018);
            applyZoom(zoomRef.current * factor, { clientX: event.clientX, clientY: event.clientY });
        };
        el.addEventListener('wheel', onWheel, { passive: false });
        return () => el.removeEventListener('wheel', onWheel);
    }, [applyZoom]);

    const fit = useCallback(() => {
        const el = scrollerRef.current;
        if (!el) return;
        const span = Math.max(1, layout.maxTurn - layout.minTurn);
        const inner = Math.max(120, el.clientWidth - layout.padL - 72);
        const next = clampZoom(inner / (span * (narrow ? 72 : 88)));
        zoomAnchorRef.current = null;
        scrollToLatestRef.current = true;
        pendingZoomRef.current = next;
        setZoom(next);
    }, [layout.maxTurn, layout.minTurn, layout.padL, narrow]);

    const onPointerDown = (event) => {
        if (event.button !== 0 && event.button !== 1) return;
        if (event.button === 0 && event.target.closest('button, a, input, textarea, select')) return;
        if (event.button === 1) event.preventDefault();
        const el = scrollerRef.current;
        if (!el) return;
        el.setPointerCapture(event.pointerId);
        dragRef.current = {
            x: event.clientX,
            y: event.clientY,
            sl: el.scrollLeft,
            st: el.scrollTop,
        };
        el.classList.add('is-panning');
    };

    const onPointerMove = (event) => {
        const drag = dragRef.current;
        const el = scrollerRef.current;
        if (!drag || !el) return;
        el.scrollLeft = drag.sl - (event.clientX - drag.x);
        el.scrollTop = drag.st - (event.clientY - drag.y);
    };

    const endPan = (event) => {
        const el = scrollerRef.current;
        dragRef.current = null;
        el?.classList.remove('is-panning');
        if (el && event?.pointerId != null) {
            try { el.releasePointerCapture(event.pointerId); } catch { /* ignore */ }
        }
    };

    const markerId = `et-tl-arrow-${svgId}`;

    return (
        <div className={['et-tl', className, narrow ? 'et-tl--narrow' : ''].filter(Boolean).join(' ')}>
            <div className="et-tl-tools">
                <GhostButton type="button" className="et-btn--sm" onClick={fit} title="Fit">
                    <CornersOut size={16} aria-hidden />
                    Fit
                </GhostButton>
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    onClick={() => applyZoom(zoom + 0.15)}
                    title="Zoom in"
                >
                    <MagnifyingGlassPlus size={16} aria-hidden />
                </GhostButton>
                <GhostButton
                    type="button"
                    className="et-btn--sm"
                    onClick={() => applyZoom(zoom - 0.15)}
                    title="Zoom out"
                >
                    <MagnifyingGlassMinus size={16} aria-hidden />
                </GhostButton>
                <GhostButton type="button" className="et-btn--sm" onClick={loadTree} title="Refresh">
                    <ArrowClockwise size={16} aria-hidden />
                    Refresh
                </GhostButton>
                <span className="et-tl-legend" aria-hidden>
                    <i className="et-tl-bead__dot et-tl-bead__dot--start" /> begin
                    <i className="et-tl-bead__dot et-tl-bead__dot--turn is-major" /> event
                    <i className="et-tl-bead__dot et-tl-bead__dot--fork" /> fork
                    <i className="et-tl-bead__dot et-tl-bead__dot--end" /> now
                </span>
            </div>

            <div className="et-tl-stage">
                <div
                    ref={scrollerRef}
                    className="et-tl-scroller"
                    aria-label="Branching timeline. Drag to pan, scroll to zoom."
                    title="Drag to pan. Scroll to zoom."
                    onPointerDown={onPointerDown}
                    onPointerMove={onPointerMove}
                    onPointerUp={endPan}
                    onPointerCancel={endPan}
                    onLostPointerCapture={endPan}
                    onAuxClick={(event) => event.preventDefault()}
                >
                    {loadError ? (
                        <p className="et-tl-empty" role="alert">{loadError}</p>
                    ) : layout.beads.length === 0 ? (
                        <p className="et-tl-empty">No turns in this playthrough yet.</p>
                    ) : (
                        <div className="et-tl-canvas" style={{ width: layout.width, height: layout.height }}>
                            <svg className="et-tl-svg" width={layout.width} height={layout.height} aria-hidden>
                                <defs>
                                    <marker
                                        id={markerId}
                                        markerWidth="10"
                                        markerHeight="8"
                                        refX="8"
                                        refY="4"
                                        orient="auto"
                                        markerUnits="userSpaceOnUse"
                                    >
                                        <path d="M 0 0 L 10 4 L 0 8 Z" className="et-tl-arrowhead" />
                                    </marker>
                                </defs>
                                {layout.ticks.map((tick) => (
                                    <line
                                        key={`grid-${tick.turn}`}
                                        className="et-tl-grid"
                                        x1={tick.x}
                                        y1={24}
                                        x2={tick.x}
                                        y2={layout.rulerY - 10}
                                    />
                                ))}
                                <line
                                    className="et-tl-ruler"
                                    x1={layout.padL}
                                    y1={layout.rulerY}
                                    x2={layout.width - 28}
                                    y2={layout.rulerY}
                                    markerEnd={`url(#${markerId})`}
                                />
                                {layout.ticks.map((tick) => (
                                    <g key={`tick-${tick.turn}`}>
                                        <line
                                            className="et-tl-ruler-tick"
                                            x1={tick.x}
                                            y1={layout.rulerY - 5}
                                            x2={tick.x}
                                            y2={layout.rulerY + 5}
                                        />
                                        <text
                                            className="et-tl-axis-label"
                                            x={tick.x}
                                            y={layout.rulerY + 16}
                                            textAnchor="middle"
                                        >
                                            T{tick.turn}
                                        </text>
                                    </g>
                                ))}
                                {layout.forks.map((fork) => (
                                    <path
                                        key={`${fork.parent}-${fork.child}`}
                                        className="et-tl-fork"
                                        d={fork.d}
                                        style={laneStyle(fork.color)}
                                    />
                                ))}
                                {layout.pearls.map((pearl) => (
                                    <line
                                        key={`stem-${pearl.key}`}
                                        className="et-tl-stem"
                                        x1={pearl.x}
                                        y1={pearl.beadY}
                                        x2={pearl.x}
                                        y2={pearl.y}
                                        style={laneStyle(pearl.color)}
                                    />
                                ))}
                                {layout.spines.map((spine) => (
                                    spine.beads.length > 1 ? (
                                        <line
                                            key={`spine-${spine.sessionId}`}
                                            className={`et-tl-spine${spine.isActive ? ' is-active' : ''}`}
                                            x1={spine.startX}
                                            y1={spine.y}
                                            x2={spine.endX}
                                            y2={spine.y}
                                            style={laneStyle(spine.color)}
                                        />
                                    ) : null
                                ))}
                            </svg>

                            <div className="et-tl-gutter" style={{ height: layout.height }}>
                                {layout.spines.map((spine) => (
                                    <div
                                        key={`lane-${spine.sessionId}`}
                                        className={`et-tl-lane${spine.isActive ? ' is-active' : ''}`}
                                        style={laneStyle(spine.color, { top: spine.y })}
                                    >
                                        <span className="et-tl-lane__swatch" />
                                        <span className="et-tl-lane__name" title={spine.label}>
                                            {clipPreview(spine.label, 22)}
                                        </span>
                                        {spine.isActive ? <span className="et-tl-lane__now">Now</span> : null}
                                    </div>
                                ))}
                            </div>

                            {layout.pearls.map((pearl) => {
                                const isSel = selected?.key === pearl.beadKey;
                                return (
                                    <button
                                        key={pearl.key}
                                        type="button"
                                        className={[
                                            'et-tl-pearl',
                                            `et-tl-pearl--${pearl.side}`,
                                            pearl.isActiveSession ? 'is-live' : '',
                                            isSel ? 'is-selected' : '',
                                        ].filter(Boolean).join(' ')}
                                        style={laneStyle(pearl.color, { left: pearl.x, top: pearl.y })}
                                        aria-label={`Turn ${pearl.turn}: ${pearl.text}`}
                                        aria-current={isSel ? 'true' : undefined}
                                        onClick={() => setSelectedKey(pearl.beadKey)}
                                    >
                                        <span className="et-tl-pearl__card">
                                            <span className="et-tl-pearl__turn">T{pearl.turn}</span>
                                            <span className="et-tl-pearl__text">{pearl.text}</span>
                                        </span>
                                    </button>
                                );
                            })}

                            {layout.beads.map((bead) => {
                                const isSel = selected?.key === bead.key;
                                const hasPearl = !!bead.pearlSide;
                                return (
                                    <button
                                        key={bead.key}
                                        type="button"
                                        className={[
                                            'et-tl-bead',
                                            `et-tl-bead--${bead.kind}`,
                                            bead.major ? 'is-major' : 'is-minor',
                                            bead.isActiveSession ? 'is-live' : '',
                                            isSel ? 'is-selected' : '',
                                        ].filter(Boolean).join(' ')}
                                        style={laneStyle(bead.color, { left: bead.x, top: bead.y })}
                                        aria-label={`${beadKindLabel(bead)} ${bead.turn}, ${bead.label}`}
                                        aria-current={isSel ? 'true' : undefined}
                                        title={clipPreview(bead.user || bead.narration, 80) || `T${bead.turn}`}
                                        onClick={() => setSelectedKey(bead.key)}
                                    >
                                        <span className={`et-tl-bead__dot et-tl-bead__dot--${bead.kind}`} />
                                        {!hasPearl && (isSel || bead.isStart || bead.isLatest || bead.isForkPoint) ? (
                                            <span className="et-tl-bead__n">T{bead.turn}</span>
                                        ) : null}
                                    </button>
                                );
                            })}
                        </div>
                    )}
                </div>

                <aside className="et-tl-inspect" aria-live="polite">
                    {loadError ? (
                        <p className="et-tl-inspect__muted">{loadError}</p>
                    ) : selected ? (
                        <>
                            <p className="et-tl-inspect__meta">
                                T{selected.turn}
                                <span aria-hidden>·</span>
                                {beadKindLabel(selected)}
                                <span aria-hidden>·</span>
                                {selected.label}
                            </p>
                            <div className="et-tl-inspect__turn">
                                {selected.user ? (
                                    <InspectMiniMsg
                                        role="user"
                                        name={userCharName}
                                        url={portraitUrlForName(userCharName)}
                                        text={selected.user}
                                        markers={proseMarkers}
                                        showPortrait={showPortraits}
                                    />
                                ) : null}
                                {selected.narration ? (
                                    <InspectMiniMsg
                                        role="ai"
                                        name={aiInspect.name}
                                        url={aiInspect.url}
                                        world={aiInspect.world}
                                        text={selected.narration}
                                        markers={proseMarkers}
                                        showPortrait={showPortraits}
                                    />
                                ) : null}
                                {!selected.user && !selected.narration ? (
                                    <p className="et-tl-inspect__muted">No preview stored for this turn.</p>
                                ) : null}
                            </div>
                            <div className="et-tl-inspect__actions">
                                {selected.isActiveSession ? (
                                    <>
                                        <GhostButton
                                            type="button"
                                            className="et-btn--sm"
                                            onClick={() => {
                                                if (loadError || selected.turn == null) return;
                                                onRewindTurn?.(selected.turn);
                                            }}
                                        >
                                            Rewind here
                                        </GhostButton>
                                        <PrimaryButton
                                            type="button"
                                            className="et-btn--sm"
                                            onClick={() => {
                                                if (loadError || selected.turn == null) return;
                                                onBranchTurn?.(selected.turn);
                                            }}
                                        >
                                            <GitBranch size={14} aria-hidden />
                                            Fork here
                                        </PrimaryButton>
                                    </>
                                ) : (
                                    <PrimaryButton
                                        type="button"
                                        className="et-btn--sm"
                                        onClick={() => loadSession?.(selected.sessionId)}
                                    >
                                        Open this chat
                                    </PrimaryButton>
                                )}
                            </div>
                        </>
                    ) : (
                        <p className="et-tl-inspect__muted">Select a turn on the graph.</p>
                    )}
                </aside>
            </div>
        </div>
    );
}
