/**
 * Turn + chapter progress. `chapterTurns` comes from session_prefs (default 20).
 */
export default function TurnTracker({ turnCount = 0, chapterTurns = 20, compact = false }) {
    const span = Math.max(1, Number(chapterTurns) || 20);
    const chapterNum = Math.floor(turnCount / span) + 1;
    const turnInChapter = (turnCount % span) + 1;
    const pct = Math.min(100, (turnInChapter / span) * 100);

    if (compact) {
        return (
            <div
                className="turn-tracker turn-tracker--compact"
                title={`Chapter ${chapterNum}, turn ${turnInChapter} of ${span}`}
            >
                <div className="tt-compact-head">
                    <span className="tt-compact-ch">Ch. {chapterNum}</span>
                    <span className="tt-compact-turn font-mono">
                        {turnInChapter}/{span}
                    </span>
                </div>
                <div className="tt-progress-track" aria-hidden>
                    <div className="tt-progress-fill" style={{ width: `${pct}%` }} />
                </div>
            </div>
        );
    }

    return (
        <div className="turn-tracker">
            <div className="tt-row">
                <span className="tt-label">Turn</span>
                <span className="tt-value">{turnCount}</span>
            </div>
            <div className="tt-row">
                <span className="tt-label">Chapter</span>
                <span className="tt-value">{chapterNum}</span>
            </div>
            <div className="tt-row tt-row--sub">
                <span className="tt-label">In chapter</span>
                <span className="tt-value tt-value--sub">
                    {turnInChapter} / {span}
                </span>
            </div>
            <div className="tt-progress-track" aria-label={`Chapter progress ${turnInChapter} of ${span}`}>
                <div className="tt-progress-fill" style={{ width: `${pct}%` }} />
            </div>
        </div>
    );
}
