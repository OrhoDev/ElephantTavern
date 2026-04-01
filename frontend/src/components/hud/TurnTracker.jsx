export default function TurnTracker({ turnCount }) {
    const chapterNum = Math.floor(turnCount / 20) + 1;
    const turnInChapter = (turnCount % 20) + 1;

    return (
        <div className="turn-tracker">
            <div className="tt-row">
                <span className="tt-label">Turn</span>
                <span className="tt-value">{turnCount}</span>
            </div>
            <div className="tt-row">
                <span className="tt-label">Ch.</span>
                <span className="tt-value">{chapterNum}</span>
            </div>
            <div className="tt-progress-track">
                <div
                    className="tt-progress-fill"
                    style={{ width: `${(turnInChapter / 20) * 100}%` }}
                />
            </div>
        </div>
    );
}
