/** Words for the state of the backups, shared by Home and Settings. */

export function backupWhen(at) {
    const day = new Date(at);
    if (Number.isNaN(day.getTime())) return String(at || '');
    return day.toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function storyCount(n) {
    if (n === null || n === undefined) return 'stories unreadable';
    return `${n} ${n === 1 ? 'story' : 'stories'}`;
}

/** The newest backup that has stories to bring back. */
export function bestBackup(info) {
    return (info?.backups || []).find((row) => row.kind !== 'before_restore' && row.stories > 0) || null;
}

/** What the player has to know, or an empty string when all is well. */
export function backupProblem(info) {
    if (!info || info.restore) return '';
    switch (info.problem) {
        case 'damaged':
            return bestBackup(info)
                ? 'Your stories file is damaged. You can bring back a backup.'
                : 'Your stories file is damaged, and there is no backup yet. Keep the file: a repair may still be possible.';
        case 'missing':
            return 'Your stories file was missing, so the app started with an empty one. You can bring back a backup.';
        case 'space':
            return 'Not enough free disk space for today’s backup.';
        case 'restore':
            return 'The backup could not be brought back. Your data is as it was before.';
        case 'failed':
            return 'Today’s backup could not be made.';
        default:
            return '';
    }
}
