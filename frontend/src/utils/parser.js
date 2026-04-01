export function parseNarration(raw) {
    const panels = [];

    const sentencePanels = (text) => {
        const normalized = String(text || '').replace(/\s+/g, ' ').trim();
        if (!normalized) return [];
        const sentences = normalized.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [normalized];
        const cleaned = sentences.map(s => s.trim()).filter(Boolean);
        const out = [];
        let i = 0;
        while (i < cleaned.length) {
            const current = cleaned[i];
            const next = cleaned[i + 1];
            // Keep 1 sentence per panel by default; merge only tiny fragments.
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

        let speakerPrefix = null;
        const speakerMatch = working.match(/^([A-Za-z][A-Za-zÀ-ÿ\s\-]{1,30}):\s*/);
        if (speakerMatch) {
            speakerPrefix = speakerMatch[1].trim();
            working = working.slice(speakerMatch[0].length).trim();
        }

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
            chunks.forEach(chunk => out.push({ type: 'explanation', text: chunk }));
        };

        for (const item of found) {
            const before = working.slice(cursor, item.idx).trim();
            if (before) pushPlain(before);

            const tok = item.token.trim();
            if (/^\*\*[^*]+\*\*$/.test(tok)) {
                out.push({ type: 'impact', text: tok.replace(/\*\*/g, '').trim() });
            } else if (/^\*[^*]+\*$/.test(tok)) {
                const txt = tok.slice(1, -1).trim();
                if (speakerPrefix && !speakerUsed && item.idx === 0) {
                    out.push({ type: 'thought', speaker: speakerPrefix, text: txt });
                    speakerUsed = true;
                } else {
                    out.push({ type: 'thought', text: txt });
                }
            } else if (/^["“«][^"”»]+["”»]$/.test(tok)) {
                const txt = tok.slice(1, -1).trim();
                if (speakerPrefix && !speakerUsed && item.idx === 0) {
                    out.push({ type: 'dialogue', speaker: speakerPrefix, text: txt, shout: txt.endsWith('!') });
                    speakerUsed = true;
                } else {
                    out.push({ type: 'dialogue', text: txt, shout: txt.endsWith('!') });
                }
            }
            cursor = item.idx + item.token.length;
        }

        const after = working.slice(cursor).trim();
        if (after) pushPlain(after);
        return out.length ? out : null;
    };

    (raw || '').split('\n').forEach(line => {
        const t = line.trim();
        if (!t) return;

        const mixed = parseMixedSegments(t);
        if (mixed && mixed.length > 1) {
            panels.push(...mixed);
            return;
        }

        // 1. Big Moment / Impact: **text**
        if (/^\*\*[^*]+\*\*$/.test(t)) {
            panels.push({ type: 'impact', text: t.replace(/\*\*/g, '').trim() });
            return;
        }

        // 2. Thought: Name: *text* OR *text*
        // Match Speaker: *Thought*
        const sthm = t.match(/^([A-Za-z][A-Za-zÀ-ÿ\s\-]{1,30}):\s*\*([^*]+)\*$/i);
        if (sthm) {
            panels.push({ type: 'thought', speaker: sthm[1].trim(), text: sthm[2].trim() });
            return;
        }
        // Match solo *Thought*
        if (/^\*[^*]+\*$/.test(t)) {
            panels.push({ type: 'thought', text: t.replace(/\*/g, '').trim() });
            return;
        }

        // 3. Dialogue: Name: "text" OR "text"
        // Match Speaker: "Dialogue"
        const dm = t.match(/^([A-Za-z][A-Za-zÀ-ÿ\s\-]{1,30}):\s*["“«''](.+?)["”»'']$/i);
        if (dm) {
            const txt = dm[2].trim();
            panels.push({ type: 'dialogue', speaker: dm[1].trim(), text: txt, shout: txt.endsWith('!') });
            return;
        }
        // Match solo "Dialogue"
        const soloDialogue = t.match(/^["“«''](.+?)["”»'']$/);
        if (soloDialogue) {
            const txt = soloDialogue[1].trim();
            panels.push({ type: 'dialogue', text: txt, shout: txt.endsWith('!') });
            return;
        }

        // 4. System / Background [Retained for stability]
        if (t.startsWith('[') && t.endsWith(']')) { 
            panels.push({ type: 'status', text: t.slice(1, -1) }); 
            return; 
        }
        if (t.startsWith('⚙️')) { 
            panels.push({ type: 'sys_event', text: t.replace('⚙️', '').trim() }); 
            return; 
        }

        // 5. Action (Default Fallback)
        // Checks if it's a very short ALL CAPS line (legacy exclamation)
        if (/^[A-Z\s!?\.…]{3,30}$/.test(t) && t.replace(/[^A-Z]/g, '').length > 2) { 
            panels.push({ type: 'exclamation', text: t }); 
            return; 
        }

        const chunks = sentencePanels(t);
        chunks.forEach(chunk => panels.push({ type: 'explanation', text: chunk }));
    });
    return panels;
}
