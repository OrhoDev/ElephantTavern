/** Layout helpers for the session fork graph. Pure — no DOM. */

export const STEM_H = 76;
export const PEARL_MIN_GAP = 248;
/** Sticky lane rail (~10.25rem) plus half a pearl card so T1 is not under the fade. */
export const LANE_GUTTER_PX = 164;
export const PEARL_CARD_HALF_PX = 88;
export const PAD_L = LANE_GUTTER_PX + PEARL_CARD_HALF_PX + 24;
export const LANE_COLORS = ['#A1A1AA', '#8B8B96', '#9A9590', '#71717A', '#B4B0A8', '#6E6E76'];

export function clipPreview(text, limit = 72) {
    const raw = String(text || '').replace(/\s+/g, ' ').trim();
    if (raw.length <= limit) return raw;
    return `${raw.slice(0, Math.max(0, limit - 1)).trimEnd()}…`;
}

export function turnNo(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n : 0;
}

export function childrenByParent(edges) {
    const map = {};
    for (const edge of edges || []) {
        const parent = String(edge?.parent || '').trim();
        const child = String(edge?.child || '').trim();
        if (!parent || !child) continue;
        if (!map[parent]) map[parent] = [];
        map[parent].push(child);
    }
    return map;
}

export function pathToActive(nodes, activeId) {
    const list = Array.isArray(nodes) ? nodes : [];
    const byId = Object.fromEntries(
        list.map((n) => [String(n.session_id || ''), n]).filter(([id]) => id),
    );
    const chain = [];
    const seen = new Set();
    let cur = String(activeId || '').trim();
    while (cur && byId[cur] && !seen.has(cur)) {
        seen.add(cur);
        chain.push(cur);
        cur = String(byId[cur].parent_session_id || '').trim();
    }
    chain.reverse();
    return chain;
}

export function laneColor(sessionId) {
    const s = String(sessionId || '');
    let h = 0;
    for (let i = 0; i < s.length; i += 1) {
        h = (h * 33 + s.charCodeAt(i)) >>> 0;
    }
    return LANE_COLORS[h % LANE_COLORS.length];
}

export function assignLanes(nodes, edges, activeId) {
    const list = Array.isArray(nodes) ? nodes : [];
    const kids = childrenByParent(edges);
    const rootId = String(
        list.find((n) => !n.parent_session_id)?.session_id
        || list[0]?.session_id
        || '',
    );
    const main = new Set(pathToActive(list, activeId));
    const lanes = {};

    function takeLane(preferred) {
        const taken = new Set(Object.values(lanes));
        if (!taken.has(preferred)) return preferred;
        let mag = 1;
        let sign = 1;
        while (mag < 64) {
            const next = preferred + sign * mag;
            if (!taken.has(next)) return next;
            if (sign > 0) sign = -1;
            else {
                sign = 1;
                mag += 1;
            }
        }
        return preferred + taken.size + 1;
    }

    function place(id, preferred) {
        const sid = String(id || '');
        if (!sid || lanes[sid] != null) return;
        const lane = takeLane(preferred);
        lanes[sid] = lane;
        const children = kids[sid] || [];
        const mainChild = children.find((c) => main.has(c));
        const sides = children.filter((c) => c !== mainChild);
        if (mainChild) place(mainChild, lane);
        let mag = 1;
        let sign = 1;
        for (const child of sides) {
            place(child, lane + sign * mag);
            if (sign > 0) {
                sign = -1;
            } else {
                sign = 1;
                mag += 1;
            }
        }
    }

    if (rootId) place(rootId, 0);
    for (const node of list) {
        const sid = String(node.session_id || '');
        if (sid && lanes[sid] == null) place(sid, 0);
    }

    const vals = Object.values(lanes);
    const min = vals.length ? Math.min(...vals) : 0;
    const shifted = {};
    for (const [key, value] of Object.entries(lanes)) {
        shifted[key] = value - min;
    }
    const maxLane = shifted && Object.keys(shifted).length
        ? Math.max(0, ...Object.values(shifted))
        : 0;
    return { lanes: shifted, maxLane, rootId, kids };
}

export function uniqueTurnStart(node) {
    const prev = Array.isArray(node?.turns) ? node.turns : [];
    const nums = prev.map((row) => turnNo(row.turn));
    const lowest = nums.length ? Math.min(...nums) : 1;
    const parent = String(node?.parent_session_id || '').trim();
    if (!parent) return lowest;
    return Math.max(lowest, turnNo(node?.fork_turn) + 1);
}

/** Branch Timeline Slide elbows: rise off the parent, then run into the child. */
export function forkPath(x1, y1, x2, y2) {
    const ax = Number(x1) || 0;
    const ay = Number(y1) || 0;
    const bx = Number(x2) || 0;
    const by = Number(y2) || 0;
    if (ay === by) return `M ${ax} ${ay} L ${bx} ${by}`;
    const dir = bx >= ax ? 1 : -1;
    const run = Math.max(36, Math.abs(bx - ax) * 0.42);
    const elbow = ax + dir * run;
    return `M ${ax} ${ay} L ${elbow} ${by} L ${bx} ${by}`;
}

export function spaceTicks(ticks, minPx = 56) {
    const sorted = [...(ticks || [])].sort((a, b) => a.x - b.x);
    if (sorted.length <= 2) return sorted;
    const first = sorted[0];
    const last = sorted[sorted.length - 1];
    const kept = [first];
    for (const tick of sorted.slice(1, -1)) {
        if (tick.x - kept[kept.length - 1].x >= minPx && last.x - tick.x >= minPx) {
            kept.push(tick);
        }
    }
    if (last.x !== first.x) kept.push(last);
    return kept;
}

export function majorStep(span) {
    const n = Math.max(1, Number(span) || 1);
    if (n <= 6) return 1;
    if (n <= 14) return 2;
    if (n <= 32) return 4;
    return 5;
}

function previewsByTurn(node) {
    const map = new Map();
    for (const row of node?.turns || []) {
        map.set(turnNo(row.turn), row);
    }
    return map;
}

function markMajors(sessionBeads) {
    if (!sessionBeads.length) return;
    const n = sessionBeads.length;
    const step = n <= 10 ? 1 : n <= 18 ? 2 : 3;
    sessionBeads.forEach((bead, i) => {
        bead.major = !!(
            bead.isStart
            || bead.isLatest
            || bead.isForkPoint
            || i % step === 0
        );
    });
}

export function assignPearls(beads, opts = {}) {
    const minGap = Number(opts.minGap) > 0 ? Number(opts.minGap) : PEARL_MIN_GAP;
    const stemH = Number(opts.stemH) > 0 ? Number(opts.stemH) : STEM_H;
    const byLane = new Map();
    for (const bead of beads || []) {
        const lane = bead.lane ?? 0;
        if (!byLane.has(lane)) byLane.set(lane, []);
        byLane.get(lane).push(bead);
    }
    const pearls = [];
    for (const [lane, list] of byLane) {
        list.sort((a, b) => a.turn - b.turn);
        const lastX = { up: -Infinity, down: -Infinity };
        let prefer = lane % 2 === 0 ? 'up' : 'down';
        for (const bead of list) {
            const hasBeat = !!(bead.user || bead.narration || bead.isStart || bead.isLatest || bead.isForkPoint);
            if (!hasBeat) continue;
            const text = clipPreview(bead.user || bead.narration, 40)
                || (bead.isStart ? 'Story begins' : bead.isLatest ? 'Now' : bead.isForkPoint ? 'Fork' : `T${bead.turn}`);
            const order = prefer === 'up' ? ['up', 'down'] : ['down', 'up'];
            const side = order.find((s) => bead.x - lastX[s] >= minGap);
            if (!side) continue;
            lastX[side] = bead.x;
            prefer = side === 'up' ? 'down' : 'up';
            bead.pearlSide = side;
            bead.pearlText = text;
            pearls.push({
                key: `pearl-${bead.key}`,
                beadKey: bead.key,
                sessionId: bead.sessionId,
                turn: bead.turn,
                x: bead.x,
                y: bead.y + (side === 'up' ? -stemH : stemH),
                beadY: bead.y,
                side,
                text,
                color: bead.color,
                isActiveSession: !!bead.isActiveSession,
            });
        }
    }
    return pearls;
}

export function layoutBranchTimeline(nodes, edges, opts = {}) {
    const beadGapX = Number(opts.beadGapX) > 0 ? Number(opts.beadGapX) : 88;
    const laneGapY = Number(opts.laneGapY) > 0 ? Number(opts.laneGapY) : 228;
    const padL = opts.padL ?? PAD_L;
    const padT = opts.padT ?? 118;
    const padR = opts.padR ?? 88;
    const padB = opts.padB ?? 118;
    const rulerH = opts.rulerH ?? 36;
    const minHeight = Number(opts.minHeight) > 0 ? Number(opts.minHeight) : 0;

    const list = Array.isArray(nodes) ? nodes : [];
    const byId = Object.fromEntries(
        list.map((n) => [String(n.session_id || ''), n]).filter(([id]) => id),
    );
    const activeId = String(list.find((n) => n.is_active)?.session_id || '');
    const { lanes, maxLane, rootId, kids } = assignLanes(list, edges, activeId);

    const forksOn = {};
    for (const edge of edges || []) {
        const parent = String(edge?.parent || '').trim();
        const ft = turnNo(edge?.fork_turn);
        if (!parent || ft < 1) continue;
        if (!forksOn[parent]) forksOn[parent] = new Set();
        forksOn[parent].add(ft);
    }

    const beads = [];
    for (const node of list) {
        const sid = String(node.session_id || '');
        if (!sid) continue;
        const lane = lanes[sid] ?? 0;
        const y = padT + lane * laneGapY;
        const color = laneColor(sid);
        const prev = previewsByTurn(node);
        const startTurn = uniqueTurnStart(node);
        const maxFromPrev = prev.size ? Math.max(...prev.keys()) : 0;
        const maxT = Math.max(turnNo(node.turn_count), maxFromPrev, startTurn);
        const parentId = String(node.parent_session_id || '').trim();

        const turnSet = new Set(prev.keys());
        if (forksOn[sid]) {
            for (const t of forksOn[sid]) turnSet.add(t);
        }
        turnSet.add(startTurn);
        turnSet.add(maxT);
        const turns = [...turnSet]
            .filter((t) => t >= startTurn && t <= maxT)
            .sort((a, b) => a - b);

        if (!turns.length) {
            const turn = startTurn;
            beads.push({
                key: `${sid}:${turn}`,
                sessionId: sid,
                turn,
                lane,
                y,
                color,
                user: '',
                narration: '',
                kind: 'stub',
                isActiveSession: !!node.is_active,
                isLatest: true,
                isForkPoint: false,
                isStart: !parentId,
                major: true,
                label: node.label || sid,
            });
            continue;
        }

        for (const turn of turns) {
            const preview = prev.get(turn) || {};
            const isStart = !parentId && turn === turns[0];
            const isLatest = turn === turns[turns.length - 1];
            const isForkPoint = !!forksOn[sid]?.has(turn);
            let kind = 'turn';
            if (isStart) kind = 'start';
            else if (isForkPoint) kind = 'fork';
            else if (isLatest) kind = 'end';
            beads.push({
                key: `${sid}:${turn}`,
                sessionId: sid,
                turn,
                lane,
                y,
                color,
                user: preview.user || '',
                narration: preview.narration || '',
                kind,
                isActiveSession: !!node.is_active,
                isLatest,
                isForkPoint,
                isStart,
                major: false,
                label: node.label || sid,
            });
        }
    }

    let minTurn = Infinity;
    let maxTurn = 0;
    for (const bead of beads) {
        if (bead.turn < minTurn) minTurn = bead.turn;
        if (bead.turn > maxTurn) maxTurn = bead.turn;
    }
    if (!Number.isFinite(minTurn)) minTurn = 1;

    for (const bead of beads) {
        bead.x = padL + (bead.turn - minTurn) * beadGapX;
    }

    const bySession = {};
    for (const bead of beads) {
        if (!bySession[bead.sessionId]) bySession[bead.sessionId] = [];
        bySession[bead.sessionId].push(bead);
    }
    for (const arr of Object.values(bySession)) {
        arr.sort((a, b) => a.turn - b.turn);
        markMajors(arr);
    }

    const spines = Object.entries(bySession).map(([sessionId, arr]) => ({
        sessionId,
        isActive: !!byId[sessionId]?.is_active,
        label: byId[sessionId]?.label || sessionId,
        lane: lanes[sessionId] ?? 0,
        color: laneColor(sessionId),
        y: padT + (lanes[sessionId] ?? 0) * laneGapY,
        startX: arr[0]?.x ?? padL,
        endX: arr[arr.length - 1]?.x ?? padL,
        beads: arr,
    }));

    const point = (sessionId, turn) => ({
        x: padL + (turn - minTurn) * beadGapX,
        y: padT + (lanes[sessionId] ?? 0) * laneGapY,
    });

    const forks = [];
    for (const edge of edges || []) {
        const parent = String(edge?.parent || '').trim();
        const child = String(edge?.child || '').trim();
        const ft = turnNo(edge?.fork_turn);
        if (!parent || !child || !byId[parent] || !byId[child]) continue;
        const childBeads = bySession[child] || [];
        const to = childBeads[0];
        const destTurn = to?.turn ?? ft + 1;
        const from = point(parent, ft || destTurn);
        const dest = to ? { x: to.x, y: to.y } : point(child, destTurn);
        forks.push({
            parent,
            child,
            forkTurn: ft,
            color: laneColor(child),
            x1: from.x,
            y1: from.y,
            x2: dest.x,
            y2: dest.y,
            d: forkPath(from.x, from.y, dest.x, dest.y),
        });
    }

    const rawH = padT + maxLane * laneGapY + padB;
    const width = padL + Math.max(0, maxTurn - minTurn) * beadGapX + padR;
    const height = Math.max(rawH + rulerH, minHeight);
    const shiftY = Math.max(0, Math.round((height - rulerH - rawH) / 2));
    if (shiftY) {
        for (const bead of beads) bead.y += shiftY;
        for (const spine of spines) spine.y += shiftY;
        for (const fork of forks) {
            fork.y1 += shiftY;
            fork.y2 += shiftY;
            fork.d = forkPath(fork.x1, fork.y1, fork.x2, fork.y2);
        }
    }

    const pearls = assignPearls(beads, {
        minGap: PEARL_MIN_GAP,
        stemH: STEM_H,
    });
    const pearlKeys = new Set(pearls.map((p) => p.beadKey));
    for (const bead of beads) {
        if (pearlKeys.has(bead.key)) bead.major = true;
    }

    const span = Math.max(1, maxTurn - minTurn);
    const tickStep = span > 40 ? 10 : span > 16 ? 5 : span > 8 ? 2 : 1;
    const rawTicks = [];
    const seenTick = new Set();
    const addTick = (t) => {
        if (t < minTurn || t > maxTurn || seenTick.has(t)) return;
        seenTick.add(t);
        rawTicks.push({
            turn: t,
            x: padL + (t - minTurn) * beadGapX,
        });
    };
    addTick(minTurn);
    addTick(maxTurn);
    for (let t = minTurn; t <= maxTurn; t += 1) {
        if (t % tickStep === 0) addTick(t);
    }
    for (const set of Object.values(forksOn)) {
        for (const t of set) addTick(t);
    }
    const ticks = spaceTicks(rawTicks, Math.max(48, beadGapX * 0.9));
    const rulerY = height - 22;

    return {
        beads,
        spines,
        forks,
        pearls,
        ticks,
        lanes,
        kids,
        rootId,
        activeId,
        minTurn,
        maxTurn,
        maxLane,
        width,
        height,
        rulerY,
        padL,
        padT: padT + shiftY,
        beadGapX,
        laneGapY,
        shiftY,
    };
}
