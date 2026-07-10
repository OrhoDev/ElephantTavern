import {
    findLastMentionedCharacter,
    inferSpeakerFromAfterQuote,
    inferSpeakerFromAttribution,
    normalizeDialogueText,
    parseSpeakerPrefix,
    sanitizeSpeakerName,
} from './speakerNames';

function isPlayerName(name, userCharacterName) {
    const raw = String(name || '').trim().toLowerCase();
    const user = String(userCharacterName || '').trim().toLowerCase();
    return Boolean(raw && user && raw === user);
}

export function parseNarration(raw, { characters = [], userCharacterName = '' } = {}) {
    const panels = [];
    let lastMentioned = null;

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
                        || inferSpeakerFromAfterQuote(between, characters, lastMentioned)
                        || findLastMentionedCharacter(before, characters, userCharacterName)
                        || lastMentioned;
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

    (raw || '').split('\n').forEach((line) => {
        const t = line.trim();
        if (!t) return;

        const mixed = parseMixedSegments(t);
        const mixedStructured =
            mixed &&
            mixed.some((p) => p.type === 'dialogue' || p.type === 'thought' || p.type === 'impact');
        if (mixed && (mixed.length > 1 || mixedStructured)) {
            panels.push(...mixed);
            return;
        }

        if (/^\*\*[^*]+\*\*$/.test(t)) {
            panels.push({ type: 'impact', text: t.replace(/\*\*/g, '').trim() });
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
            panels.push(panel);
            return;
        }
        if (/^\*[^*]+\*$/.test(t)) {
            panels.push({ type: 'thought', text: t.replace(/\*/g, '').trim() });
            return;
        }

        const dm = t.match(/^([A-Za-z][A-Za-zÀ-ÿ\s-]{1,30}):\s*["“«''](.+?)["”»'']$/i);
        if (dm) {
            const txt = normalizeDialogueText(dm[2]);
            const spk = sanitizeSpeakerName(dm[1].trim(), characters);
            const panel = { type: 'dialogue', text: txt, shout: txt.endsWith('!') };
            if (spk) {
                panel.speaker = spk;
                lastMentioned = spk;
            }
            panels.push(panel);
            return;
        }

        const soloDialogue = t.match(/^["“«''](.+?)["”»'']$/);
        if (soloDialogue) {
            const txt = normalizeDialogueText(soloDialogue[1]);
            panels.push({ type: 'dialogue', text: txt, shout: txt.endsWith('!') });
            return;
        }

        if (t.startsWith('[') && t.endsWith(']')) {
            panels.push({ type: 'status', text: t.slice(1, -1) });
            return;
        }
        if (t.startsWith('⚙️')) {
            panels.push({ type: 'sys_event', text: t.replace('⚙️', '').trim() });
            return;
        }

        if (/^[A-Z\s!?.…]{3,30}$/.test(t) && t.replace(/[^A-Z]/g, '').length > 2) {
            panels.push({ type: 'exclamation', text: t });
            return;
        }

        const chunks = sentencePanels(t);
        chunks.forEach((chunk) => {
            panels.push({ type: 'explanation', text: chunk });
            noteMentions(chunk);
        });
    });
    return panels;
}

export { sanitizeSpeakerName } from './speakerNames';
