import { getChapterName, chapterNumberFromTurn } from '../../utils/chapterNames';

export default function TurnTracker({
    turnCount = 0,
    chapterTurns = 20,
    chapterNames = null,
    compact = false,
}) {
    const span = Math.max(1, Number(chapterTurns) || 20);
    const chapterNum = chapterNumberFromTurn(turnCount, span);
    const turnInChapter = (turnCount % span) + 1;
    const turnsLeft = Math.max(0, span - turnInChapter + 1);
    const pct = Math.min(100, (turnInChapter / span) * 100);
    const chapterName = getChapterName(chapterNames, chapterNum);
    const title = chapterName
        ? `Chapter ${chapterNum}: ${chapterName}, ${turnsLeft} turn${turnsLeft === 1 ? '' : 's'} left`
        : `Chapter ${chapterNum}, ${turnsLeft} turn${turnsLeft === 1 ? '' : 's'} left`;

    if (compact) {
        return (
            <div className="turn-tracker turn-tracker--compact" title={title}>
                <div className="tt-compact-head">
                    <span className="tt-compact-ch">
                        {`Turn ${turnCount} · `}
                        {chapterName ? `Ch. ${chapterNum}: ${chapterName}` : `Ch. ${chapterNum}`}
                    </span>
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
                <span className="tt-value">
                    {chapterNum}
                    {chapterName ? <span className="tt-chapter-name">, {chapterName}</span> : null}
                </span>
            </div>
            <div className="tt-row tt-row--sub">
                <span className="tt-label">Until next</span>
                <span className="tt-value tt-value--sub">
                    {turnInChapter} / {span}
                </span>
            </div>
            <div
                className="tt-progress-track"
                aria-label={`Progress toward next chapter ${turnInChapter} of ${span}`}
            >
                <div className="tt-progress-fill" style={{ width: `${pct}%` }} />
            </div>
        </div>
    );
}
