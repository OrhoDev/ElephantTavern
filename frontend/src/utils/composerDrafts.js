/**
 * Unsent composer text per chat, kept for this browser tab.
 * A message that was sent but has no reply yet is stored apart from the draft:
 * leaving or reloading makes the server drop that turn, so the text must survive.
 */
const draftKey = (sid) => `et_draft:${sid}`;
const sentKey = (sid) => `et_draft_sent:${sid}`;

function read(key) {
    try {
        return sessionStorage.getItem(key) || '';
    } catch {
        return '';
    }
}

function write(key, text) {
    try {
        if (text) sessionStorage.setItem(key, text);
        else sessionStorage.removeItem(key);
    } catch {
        /* ignore */
    }
}

export const readDraft = (sid) => (sid ? read(draftKey(sid)) : '');
export const writeDraft = (sid, text) => { if (sid) write(draftKey(sid), String(text || '')); };
export const writeSentMessage = (sid, text) => { if (sid) write(sentKey(sid), String(text || '')); };

/** Put an unanswered message back in front of whatever was typed after it. */
export function joinDraft(message, typed) {
    const back = String(message || '');
    const rest = String(typed || '');
    if (!rest.trim() || rest.trim() === back.trim()) return back;
    return back.trim() ? `${back}\n\n${rest}` : rest;
}

/** On open: a sent message goes back into the draft unless the chat already holds its turn. */
export function recoverSentMessage(sid, lastUserInput) {
    if (!sid) return;
    const sent = read(sentKey(sid));
    if (!sent) return;
    write(sentKey(sid), '');
    if (sent.trim() === String(lastUserInput || '').trim()) return;
    writeDraft(sid, joinDraft(sent, readDraft(sid)));
}

/** Composer text minus a message that is being sent again from its own bubble. */
export function withoutMessage(composer, message) {
    const text = String(composer || '');
    const own = String(message || '').trim();
    if (!own) return text;
    if (text.trim() === own) return '';
    return text.startsWith(`${own}\n\n`) ? text.slice(own.length + 2) : text;
}
