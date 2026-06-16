/** Chapter number from global turn count and pacing. */
export function chapterNumberFromTurn(turnCount, chapterTurns = 20) {
    const span = Math.max(1, Number(chapterTurns) || 20);
    return Math.floor((Number(turnCount) || 0) / span) + 1;
}

/** Chapter number from manga page index (turn list position). */
export function chapterNumberFromIndex(idx, chapterTurns = 20) {
    const span = Math.max(1, Number(chapterTurns) || 20);
    return Math.floor((Number(idx) || 0) / span) + 1;
}

/** Lookup a chapter title from session_prefs.chapter_names. */
export function getChapterName(chapterNames, chapterNum) {
    if (!chapterNames || typeof chapterNames !== 'object') return '';
    const key = String(chapterNum);
    return String(chapterNames[key] || '').trim();
}
