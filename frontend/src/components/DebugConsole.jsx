import { useMemo } from 'react';

export default function DebugConsole({ open, setOpen, diagnostics }) {
    const snapshot = diagnostics || {};
    const compact = useMemo(() => {
        try {
            return JSON.stringify(snapshot, null, 2);
        } catch {
            return String(snapshot);
        }
    }, [snapshot]);

    return (
        <div style={{ position: 'fixed', right: 12, bottom: 12, zIndex: 9999, maxWidth: '48vw' }}>
            <button
                onClick={() => setOpen(!open)}
                style={{
                    marginBottom: 8,
                    padding: '8px 12px',
                    background: open ? '#7a1f1f' : '#111',
                    color: '#fff',
                    border: '1px solid #444',
                    cursor: 'pointer',
                    fontFamily: 'monospace'
                }}
            >
                {open ? 'Hide Diagnostics' : 'Show Diagnostics'}
            </button>
            {open && (
                <div style={{ background: '#050505', color: '#d6d6d6', border: '1px solid #444', padding: 10, maxHeight: '70vh', overflow: 'auto', fontFamily: 'monospace', fontSize: 12 }}>
                    <div style={{ marginBottom: 8, color: '#8fd3ff' }}>
                        prompt: {snapshot?.token_totals_this_turn?.prompt ?? '-'} | completion: {snapshot?.token_totals_this_turn?.completion ?? '-'} | tier: {snapshot?.tier ?? '-'}
                    </div>
                    <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{compact}</pre>
                </div>
            )}
        </div>
    );
}
