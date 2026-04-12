import { useMemo } from 'react';
import {
    Background,
    Controls,
    MiniMap,
    ReactFlow,
    useEdgesState,
    useNodesState,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';

function styleByKind(kind) {
    if (kind === 'scene') {
        return { border: '1px solid rgba(99,102,241,.55)', background: 'rgba(99,102,241,.12)', color: '#e5e7eb' };
    }
    if (kind === 'event') {
        return { border: '1px solid rgba(148,163,184,.4)', background: 'rgba(2,6,23,.55)', color: '#cbd5e1' };
    }
    return { border: '1px solid rgba(255,255,255,.22)', background: 'rgba(9,9,11,.72)', color: '#f5f5f5' };
}

function layoutGraph(rawNodes = [], rawEdges = []) {
    const sceneNodes = rawNodes.filter((n) => n.kind === 'scene');
    const charNodes = rawNodes.filter((n) => n.kind === 'character');
    const eventNodes = rawNodes.filter((n) => n.kind === 'event');

    const nodes = [];

    sceneNodes.forEach((n, i) => {
        nodes.push({
            id: n.id,
            data: { label: n.label || n.id },
            position: { x: 300 + i * 220, y: 40 },
            style: styleByKind('scene'),
        });
    });

    charNodes.forEach((n, i) => {
        const col = i % 3;
        const row = Math.floor(i / 3);
        nodes.push({
            id: n.id,
            data: { label: n.label || n.id },
            position: { x: 80 + col * 260, y: 180 + row * 120 },
            style: styleByKind('character'),
        });
    });

    eventNodes.forEach((n, i) => {
        const col = i % 2;
        const row = Math.floor(i / 2);
        nodes.push({
            id: n.id,
            data: { label: n.label || n.id },
            position: { x: 780 + col * 260, y: 160 + row * 100 },
            style: styleByKind('event'),
        });
    });

    const edges = rawEdges.map((e, i) => ({
        id: e.id || `edge-${i}`,
        source: e.source,
        target: e.target,
        label: e.label || '',
        animated: false,
        style: { stroke: 'rgba(148,163,184,.6)', strokeWidth: 1.25 },
        labelStyle: { fill: '#a1a1aa', fontSize: 11 },
        type: 'smoothstep',
    }));

    return { nodes, edges };
}

export default function WorldWebGraph({ nodes = [], edges = [] }) {
    const laid = useMemo(() => layoutGraph(nodes, edges), [nodes, edges]);
    const [rfNodes] = useNodesState(laid.nodes);
    const [rfEdges] = useEdgesState(laid.edges);

    return (
        <div style={{ width: '100%', height: 420, border: '1px solid rgba(255,255,255,.14)', background: 'rgba(2,6,23,.4)' }}>
            <ReactFlow nodes={rfNodes} edges={rfEdges} fitView fitViewOptions={{ padding: 0.2 }} proOptions={{ hideAttribution: true }}>
                <MiniMap
                    pannable
                    zoomable
                    nodeStrokeColor={() => 'rgba(255,255,255,.25)'}
                    nodeColor={() => 'rgba(15,23,42,.85)'}
                    maskColor="rgba(2,6,23,.65)"
                />
                <Controls showInteractive={false} />
                <Background color="rgba(255,255,255,.08)" gap={20} size={1} />
            </ReactFlow>
        </div>
    );
}
