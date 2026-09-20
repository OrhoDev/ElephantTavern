import { describe, expect, it } from 'vitest';
import {
    assignLanes,
    assignPearls,
    clipPreview,
    forkPath,
    layoutBranchTimeline,
    LANE_GUTTER_PX,
    PAD_L,
    PEARL_CARD_HALF_PX,
    PEARL_MIN_GAP,
    spaceTicks,
    uniqueTurnStart,
} from '../utils/timelineTree';

describe('clipPreview', () => {
    it('truncates long narration', () => {
        const out = clipPreview('word '.repeat(40), 20);
        expect(out.endsWith('…')).toBe(true);
        expect(out.length).toBeLessThanOrEqual(20);
    });
});

describe('uniqueTurnStart', () => {
    it('starts a root at its first stored turn', () => {
        expect(uniqueTurnStart({
            turns: [{ turn: 1 }, { turn: 2 }],
        })).toBe(1);
    });

    it('hides copied history on a child after the fork', () => {
        expect(uniqueTurnStart({
            parent_session_id: 'root',
            fork_turn: 3,
            turns: [{ turn: 1 }, { turn: 2 }, { turn: 3 }, { turn: 4 }],
        })).toBe(4);
    });
});

describe('assignLanes', () => {
    it('keeps the active lineage on one spine', () => {
        const nodes = [
            { session_id: 'root' },
            { session_id: 'mid', parent_session_id: 'root' },
            { session_id: 'leaf', parent_session_id: 'mid', is_active: true },
            { session_id: 'side', parent_session_id: 'root' },
        ];
        const edges = [
            { parent: 'root', child: 'mid', fork_turn: 2 },
            { parent: 'mid', child: 'leaf', fork_turn: 4 },
            { parent: 'root', child: 'side', fork_turn: 2 },
        ];
        const { lanes } = assignLanes(nodes, edges, 'leaf');
        const used = Object.values(lanes);
        expect(new Set(used).size).toBe(used.length);
        expect(Math.abs(lanes.mid - lanes.leaf)).toBe(1);
        expect(lanes.side).not.toBe(lanes.root);
    });
});

describe('layoutBranchTimeline', () => {
    it('lays a linear playthrough out as a left-to-right spine of beads', () => {
        const nodes = [{
            session_id: 'root',
            label: 'Root',
            is_active: true,
            turn_count: 4,
            turns: [
                { turn: 1, user: 'a' },
                { turn: 2, user: 'b' },
                { turn: 3, user: 'c' },
                { turn: 4, user: 'd' },
            ],
        }];
        const layout = layoutBranchTimeline(nodes, []);
        expect(layout.beads).toHaveLength(4);
        expect(layout.spines).toHaveLength(1);
        expect(layout.forks).toHaveLength(0);
        expect(layout.beads[0].x).toBeLessThan(layout.beads[3].x);
        expect(layout.beads[0].y).toBe(layout.beads[3].y);
        expect(layout.beads[0].kind).toBe('start');
        expect(layout.beads[3].kind).toBe('end');
        expect(layout.pearls.length).toBeGreaterThan(0);
        expect(new Set(layout.pearls.map((p) => p.side)).size).toBeGreaterThan(1);
    });

    it('keeps the first caption clear of the sticky lane rail', () => {
        const nodes = [{
            session_id: 'root',
            is_active: true,
            turn_count: 2,
            turns: [
                { turn: 1, user: 'Kim, would you like to go to a restaurant' },
                { turn: 2, user: 'Nice. What time?' },
            ],
        }];
        const layout = layoutBranchTimeline(nodes, []);
        expect(layout.padL).toBe(PAD_L);
        const firstPearl = layout.pearls.reduce((best, pearl) => (
            pearl.x < best.x ? pearl : best
        ));
        expect(firstPearl.x - PEARL_CARD_HALF_PX).toBeGreaterThanOrEqual(LANE_GUTTER_PX);
    });

    it('does not invent beads for missing turn numbers', () => {
        const nodes = [{
            session_id: 'root',
            is_active: true,
            turn_count: 3,
            turns: [
                { turn: 1, user: 'a' },
                { turn: 2, user: 'b' },
                { turn: 5, user: 'e' },
            ],
        }];
        const layout = layoutBranchTimeline(nodes, []);
        expect(layout.beads.map((b) => b.turn)).toEqual([1, 2, 5]);
        expect(layout.pearls.length).toBeGreaterThan(1);
    });

    it('centers a short graph when the stage is taller than the spine', () => {
        const nodes = [{
            session_id: 'root',
            is_active: true,
            turn_count: 2,
            turns: [{ turn: 1, user: 'a' }, { turn: 2, user: 'b' }],
        }];
        const compact = layoutBranchTimeline(nodes, []);
        const tall = layoutBranchTimeline(nodes, [], { minHeight: 640 });
        expect(tall.height).toBe(640);
        expect(tall.beads[0].y).toBeGreaterThan(compact.beads[0].y);
        expect(tall.rulerY).toBeGreaterThan(tall.beads[0].y);
    });

    it('peels a child off the parent at the fork turn', () => {
        const nodes = [
            {
                session_id: 'root',
                label: 'Root',
                turn_count: 5,
                turns: [1, 2, 3, 4, 5].map((turn) => ({ turn, user: `u${turn}` })),
            },
            {
                session_id: 'fork',
                label: 'Fork',
                parent_session_id: 'root',
                fork_turn: 3,
                is_active: true,
                is_branch: true,
                turn_count: 6,
                turns: [1, 2, 3, 4, 5, 6].map((turn) => ({ turn, user: `f${turn}` })),
            },
        ];
        const edges = [{ parent: 'root', child: 'fork', fork_turn: 3 }];
        const layout = layoutBranchTimeline(nodes, edges);
        const child = layout.beads.filter((b) => b.sessionId === 'fork');
        expect(child.map((b) => b.turn)).toEqual([4, 5, 6]);
        expect(layout.forks).toHaveLength(1);
        expect(layout.forks[0].y1).not.toBe(layout.forks[0].y2);
        const parentFork = layout.beads.find((b) => b.sessionId === 'root' && b.turn === 3);
        expect(parentFork.isForkPoint).toBe(true);
        expect(layout.lanes.root).not.toBe(layout.lanes.fork);
    });
});

describe('forkPath', () => {
    it('draws a straight run on the same lane', () => {
        expect(forkPath(10, 20, 40, 20)).toBe('M 10 20 L 40 20');
    });

    it('elbows onto the child lane then runs forward', () => {
        expect(forkPath(10, 20, 80, 100)).toBe('M 10 20 L 46 100 L 80 100');
    });
});

describe('spaceTicks', () => {
    it('keeps endpoints and drops labels that would collide', () => {
        const ticks = [0, 10, 20, 30, 40].map((x) => ({ x, turn: x }));
        const kept = spaceTicks(ticks, 25);
        expect(kept[0].x).toBe(0);
        expect(kept[kept.length - 1].x).toBe(40);
        expect(kept.length).toBeLessThan(ticks.length);
    });
});

describe('assignPearls', () => {
    it('alternates caption cards above and below a spine', () => {
        const beads = [0, 1, 2, 3].map((i) => ({
            key: `r:${i + 1}`,
            sessionId: 'r',
            turn: i + 1,
            lane: 0,
            x: 200 + i * 200,
            y: 120,
            hue: 152,
            user: `line ${i + 1}`,
            narration: '',
            major: true,
            isStart: i === 0,
            isLatest: i === 3,
            isForkPoint: false,
            isActiveSession: true,
        }));
        const pearls = assignPearls(beads, { minGap: 160, stemH: 50 });
        expect(pearls).toHaveLength(4);
        expect(pearls.map((p) => p.side)).toEqual(['up', 'down', 'up', 'down']);
        expect(pearls[0].y).toBeLessThan(beads[0].y);
        expect(pearls[1].y).toBeGreaterThan(beads[1].y);
    });

    it('keeps same-side caption cards farther apart than a card width', () => {
        const nodes = [{
            session_id: 'root',
            is_active: true,
            turn_count: 16,
            turns: Array.from({ length: 16 }, (_, i) => ({ turn: i + 1, user: `line ${i + 1}` })),
        }];
        const layout = layoutBranchTimeline(nodes, [], { beadGapX: 88 });
        for (const side of ['up', 'down']) {
            const xs = layout.pearls.filter((p) => p.side === side).map((p) => p.x);
            for (let i = 1; i < xs.length; i += 1) {
                expect(xs[i] - xs[i - 1]).toBeGreaterThanOrEqual(PEARL_MIN_GAP);
            }
        }
    });
});
