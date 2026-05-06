export default function ResourceBar({ label, current, max, color }) {
    if (max <= 0) return null;

    const pct = Math.max(0, Math.min(100, (current / max) * 100));
    const isLow = pct < 25;
    const fillColor = isLow ? 'var(--resource-hp-bright, var(--resource-hp))' : color;

    return (
        <div className="res-bar-wrap">
            <div className="res-bar-header">
                <span className="res-bar-label">{label}</span>
                <span className="res-bar-val">{current} / {max}</span>
            </div>
            <div className="res-bar-track">
                <div
                    className={`res-bar-fill ${isLow ? 'res-bar-low' : ''}`}
                    style={{
                        width: `${pct}%`,
                        background: fillColor,
                    }}
                />
            </div>
        </div>
    );
}
