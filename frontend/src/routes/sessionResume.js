const LS_SESSION_RESUME = 'ET_RESUME_SESSION_ID';

export function readResumeSessionId() {
    try {
        return sessionStorage.getItem(LS_SESSION_RESUME) || '';
    } catch {
        return '';
    }
}

export function writeResumeSessionId(sessionId) {
    try {
        if (sessionId) sessionStorage.setItem(LS_SESSION_RESUME, String(sessionId));
        else sessionStorage.removeItem(LS_SESSION_RESUME);
    } catch {
        /* ignore */
    }
}

export function clearResumeSessionId() {
    writeResumeSessionId('');
    try {
        localStorage.removeItem('ELEPHANTTAVERN_SESSION_ID');
    } catch {
        /* ignore */
    }
}
