import { useMemo } from 'react';
import ReactFlow, { Background, Controls, MiniMap } from 'reactflow';
import 'reactflow/dist/style.css';

function layoutNodes(nodes = []) {
    return (nodes || []).map((n, i) => {
        const col = i % 4;
        const row = Math.floor(i / 4);
        return {
            id: String(n.id),
            data: { label: n.label || n.id || 'node' },
            position: { x: col * 240, y: row * 140 },
            type: 'default',
            style: {
                borderRadius: 0,
                border: '1px solid rgba(255,255,255,0.12)',
                background: 'rgba(15,15,18,0.75)',
                color: '#e8e8e8',
                fontSize: 12,
                padding: '6px 8px',
                minWidth: 120,
            },
        };
    });
}

function layoutEdges(edges = []) {
    return (edges || []).map((e) => ({
        id: String(e.id || `${e.source}-${e.target}`),
        source: String(e.source),
        target: String(e.target),
        label: e.label || '',
        animated: false,
        style: { stroke: 'rgba(200,210,220,0.6)', strokeWidth: 1.2 },
        labelStyle: { fill: '#cfd5de', fontSize: 11 },
    }));
}

export default function WorldGraph({ nodes = [], edges = [] }) {
    const rfNodes = useMemo(() => layoutNodes(nodes), [nodes]);
    const rfEdges = useMemo(() => layoutEdges(edges), [edges]);

    return (
        <div style={{ width: '100%', height: '70vh', border: '1px solid rgba(255,255,255,0.12)', borderRadius: 0, background: 'rgba(8,8,10,0.6)' }}>
            <ReactFlow nodes={rfNodes} edges={rfEdges} fitView minZoom={0.2} maxZoom={1.8} proOptions={{ hideAttribution: true }}>
                <MiniMap
                    pannable
                    zoomable
                    style={{ background: 'rgba(12,12,14,0.9)', border: '1px solid rgba(255,255,255,0.12)', borderRadius: 0 }}
                    nodeColor={() => '#9fb0c8'}
                />
                <Controls style={{ borderRadius: 0 }} />
                <Background color="rgba(255,255,255,0.08)" gap={20} />
            </ReactFlow>
        </div>
    );
}
