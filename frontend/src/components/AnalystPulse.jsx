import { useEffect, useState } from 'react';

const PHASES = [
    { key: 'gate', label: 'Validating action…' },
    { key: 'ctx', label: 'Building grounded context…' },
    { key: 'narr', label: 'Narrating…' },
];

export default function AnalystPulse({ active, centered }) {
    const [i, setI] = useState(0);

    useEffect(() => {
        if (!active) {
            setI(0);
            return;
        }
        setI(0);
        const t1 = setTimeout(() => setI(1), 450);
        const t2 = setTimeout(() => setI(2), 1100);
        return () => {
            clearTimeout(t1);
            clearTimeout(t2);
        };
    }, [active]);

    if (!active) return null;

    const cur = PHASES[Math.min(i, PHASES.length - 1)];

    return (
        <div className={`analyst-pulse${centered ? ' analyst-pulse--center' : ''}`} aria-live="polite">
            <span className="analyst-dot" />
            <span className="analyst-label">{cur.label}</span>
        </div>
    );
}
