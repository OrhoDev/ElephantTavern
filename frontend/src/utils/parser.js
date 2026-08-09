import {
    findLastMentionedCharacter,
    inferSpeakerFromAfterQuote,
    inferSpeakerFromAttribution,
    normalizeDialogueText,
    parseSpeakerPrefix,
    rosterNames,
    sanitizeSpeakerName,
} from './speakerNames';

function isPlayerName(name, userCharacterName) {
    const raw = String(name || '').trim().toLowerCase();
    const user = String(userCharacterName || '').trim().toLowerCase();
    return Boolean(raw && user && raw === user);
}

function peekNextAttribution(lines, idx, characters) {
    if (idx + 1 >= lines.length) return null;
    const nxt = String(lines[idx + 1] || '').trim();
    if (!nxt) return null;
    const named = nxt.match(
        /^([A-Z][a-zA-ZÀ-ÿ'-]+(?:\s+[A-Z][a-zA-ZÀ-ÿ'-]+)*)\s+(?:says|said|speaks|spoke|speak|shouts|shouted|mutters|muttered|snarls|snarled|drawls|drawled|asks|asked|replies|replied)\b/i,
    );
    if (named) return sanitizeSpeakerName(named[1].trim(), characters) || null;
    if (/^(she|he)\s+(?:says|said|speaks|spoke|mutters|muttered|snarls|snarled)\b/i.test(nxt)) {
        return null;
    }
    return null;
}

function resolveSoloDialogueSpeaker({
    pendingSpeaker,
    prevNarration,
    nextExplicit,
    characters,
    userCharacterName,
}) {
    if (pendingSpeaker) return sanitizeSpeakerName(pendingSpeaker, characters) || null;
    if (nextExplicit) return nextExplicit;
    const roster = rosterNames(characters);
    const hay = String(prevNarration || '').toLowerCase();
    if (!hay || !roster.length) return null;
    const mentions = roster.filter((name) => {
        if (isPlayerName(name, userCharacterName)) return false;
        return hay.includes(name.toLowerCase());
    });
    if (mentions.length === 1) {
        return sanitizeSpeakerName(mentions[0], characters) || null;
    }
    return null;
}

export function parseNarration(raw, { characters = [], userCharacterName = '' } = {}) {
    const panels = [];
    let lastMentioned = null;
    let pendingSpeaker = null;
    let prevNarration = '';
    const lines = String(raw || '').split('\n');

    const noteMentions = (text) => {
        const who = findLastMentionedCharacter(text, characters, userCharacterName);
        if (who) lastMentioned = who;
    };

    const sentencePanels = (text) => {
        const normalized = String(text || '').replace(/\s+/g, ' ').trim();
        if (!normalized) return [];
        const sentences = normalized.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [normalized];
        const cleaned = sentences.map((s) => s.trim()).filter(Boolean);
        const out = [];
        let i = 0;
        while (i < cleaned.length) {
            const current = cleaned[i];
            const next = cleaned[i + 1];
            if (next && current.length < 38 && next.length < 38) {
                out.push(`${current} ${next}`.trim());
                i += 2;
            } else {
                out.push(current);
                i += 1;
            }
        }
        return out;
    };

    const parseMixedSegments = (line) => {
        let working = String(line || '').trim();
        if (!working) return null;

        const { speaker: speakerPrefix, rest } = parseSpeakerPrefix(working, characters);
        working = rest;

        const tokenRe = /(\*\*[^*]+\*\*|\*[^*]+\*|["“«][^"”»]+["”»])/g;
        const found = [];
        let m;
        while ((m = tokenRe.exec(working)) !== null) {
            found.push({ token: m[0], idx: m.index });
        }
        if (!found.length) return null;

        const out = [];
        let cursor = 0;
        let speakerUsed = false;

        const pushPlain = (plain) => {
            const chunks = sentencePanels(plain);
            chunks.forEach((chunk) => {
                out.push({ type: 'explanation', text: chunk });
                noteMentions(chunk);
            });
        };

        for (let fi = 0; fi < found.length; fi += 1) {
            const item = found[fi];
            const before = working.slice(cursor, item.idx).trim();
            if (before) pushPlain(before);

            const tok = item.token.trim();
            const tailEnd = fi + 1 < found.length ? found[fi + 1].idx : working.length;
            const between = working.slice(item.idx + item.token.length, tailEnd).trim();

            if (/^\*\*[^*]+\*\*$/.test(tok)) {
                out.push({ type: 'impact', text: tok.replace(/\*\*/g, '').trim() });
            } else if (/^\*[^*]+\*$/.test(tok)) {
                const txt = tok.slice(1, -1).trim();
                const spk =
                    speakerPrefix && !speakerUsed && item.idx === 0 ? speakerPrefix : null;
                const panel = { type: 'thought', text: txt };
                const speaker = sanitizeSpeakerName(spk, characters);
                if (speaker) {
                    panel.speaker = speaker;
                    speakerUsed = true;
                    lastMentioned = speaker;
                }
                out.push(panel);
            } else if (/^["“«][^"”»]+["”»]$/.test(tok)) {
                const txt = normalizeDialogueText(tok.slice(1, -1));
                let speaker = null;
                if (speakerPrefix && !speakerUsed && item.idx === 0) {
                    speaker = speakerPrefix;
                    speakerUsed = true;
                } else {
                    speaker =
                        inferSpeakerFromAttribution(before, characters, userCharacterName)
                        || inferSpeakerFromAfterQuote(between, characters, before);
                }
                speaker = sanitizeSpeakerName(speaker, characters);
                if (isPlayerName(speaker, userCharacterName)) speaker = '';
                const panel = { type: 'dialogue', text: txt, shout: txt.endsWith('!') };
                if (speaker) {
                    panel.speaker = speaker;
                    lastMentioned = speaker;
                }
                out.push(panel);
            }
            cursor = item.idx + item.token.length;
        }

        const after = working.slice(cursor).trim();
        if (after) pushPlain(after);
        return out.length ? out : null;
    };

    lines.forEach((line, idx) => {
        const t = line.trim();
        if (!t) return;

        const labelOnly = t.match(/^([A-Za-z][A-Za-zÀ-ÿ\s'-]{1,40}):\s*$/);
        if (labelOnly) {
            const spk = sanitizeSpeakerName(labelOnly[1].trim(), characters);
            if (spk) {
                pendingSpeaker = spk;
                lastMentioned = spk;
            }
            return;
        }

        const dm = t.match(/^([A-Za-z][A-Za-zÀ-ÿ\s-]{1,30}):\s*["“«''](.+?)["”»'']$/i);
        if (dm) {
            const txt = normalizeDialogueText(dm[2]);
            const spk = sanitizeSpeakerName(dm[1].trim(), characters) || pendingSpeaker;
            const panel = { type: 'dialogue', text: txt, shout: txt.endsWith('!') };
            if (spk) {
                panel.speaker = spk;
                lastMentioned = spk;
            }
            pendingSpeaker = null;
            prevNarration = '';
            panels.push(panel);
            return;
        }

        const soloDialogue = t.match(/^["“«''](.+?)["”»'']$/);
        if (soloDialogue) {
            const txt = normalizeDialogueText(soloDialogue[1]);
            const spk = resolveSoloDialogueSpeaker({
                pendingSpeaker,
                prevNarration,
                nextExplicit: peekNextAttribution(lines, idx, characters),
                characters,
                userCharacterName,
            });
            const panel = { type: 'dialogue', text: txt, shout: txt.endsWith('!') };
            if (spk) {
                panel.speaker = spk;
                lastMentioned = spk;
            }
            pendingSpeaker = null;
            prevNarration = '';
            panels.push(panel);
            return;
        }

        const mixed = parseMixedSegments(t);
        const mixedStructured =
            mixed &&
            mixed.some((p) => p.type === 'dialogue' || p.type === 'thought' || p.type === 'impact');
        if (mixed && (mixed.length > 1 || mixedStructured)) {
            if (mixed.some((p) => p.type === 'dialogue' || p.type === 'thought')) {
                pendingSpeaker = null;
            }
            panels.push(...mixed);
            prevNarration = '';
            return;
        }

        if (/^\*\*[^*]+\*\*$/.test(t)) {
            panels.push({ type: 'impact', text: t.replace(/\*\*/g, '').trim() });
            prevNarration = '';
            return;
        }

        const sthm = t.match(/^([A-Za-z][A-Za-zÀ-ÿ\s-]{1,30}):\s*\*([^*]+)\*$/i);
        if (sthm) {
            const spk = sanitizeSpeakerName(sthm[1].trim(), characters);
            const panel = { type: 'thought', text: sthm[2].trim() };
            if (spk) {
                panel.speaker = spk;
                lastMentioned = spk;
            }
            pendingSpeaker = null;
            prevNarration = '';
            panels.push(panel);
            return;
        }
        if (/^\*[^*]+\*$/.test(t)) {
            panels.push({ type: 'thought', text: t.replace(/\*/g, '').trim() });
            prevNarration = '';
            return;
        }

        if (t.startsWith('[') && t.endsWith(']')) {
            panels.push({ type: 'status', text: t.slice(1, -1) });
            prevNarration = '';
            return;
        }
        if (t.startsWith('⚙️')) {
            panels.push({ type: 'sys_event', text: t.replace('⚙️', '').trim() });
            prevNarration = '';
            return;
        }

        if (/^[A-Z\s!?.…]{3,30}$/.test(t) && t.replace(/[^A-Z]/g, '').length > 2) {
            panels.push({ type: 'exclamation', text: t });
            prevNarration = '';
            return;
        }

        const chunks = sentencePanels(t);
        const narrationBits = [];
        chunks.forEach((chunk) => {
            panels.push({ type: 'explanation', text: chunk });
            narrationBits.push(chunk);
            noteMentions(chunk);
        });
        prevNarration = narrationBits.join(' ');
    });
    return panels;
}

export { sanitizeSpeakerName } from './speakerNames';
