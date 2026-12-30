/** A look as a file, to keep or to give to somebody. */
import { normalizeLook } from './look';
import { normalizeProseColors } from './proseColors';

const KIND = 'elephanttavern-look';
const FONTS = ['neutral', 'themed'];
const SIZES = ['compact', 'comfortable', 'spacious'];

export function lookToJson({ look, fontMode, proseSize, proseColors }) {
    return JSON.stringify({ kind: KIND, version: 1, look: normalizeLook(look), fontMode, proseSize, proseColors }, null, 2);
}

/** CSS can load things from the internet. A look from somebody else must not. */
export function withoutOutsideLinks(css) {
    return String(css || '')
        .replace(/@import[^;]*;?/gi, '')
        .replace(/\\/g, '')
        .replace(/(?:url|image-set|-webkit-image-set|image|src)\(\s*(?!["']?data:)[^)]*\)/gi, 'none');
}

export function parseLook(text) {
    let raw;
    try {
        raw = JSON.parse(text);
    } catch {
        throw new Error('That file is not a look.');
    }
    if (raw?.kind !== KIND) throw new Error('That file is not a look.');
    const look = normalizeLook(raw.look);
    return {
        look: { ...look, css: withoutOutsideLinks(look.css) },
        fontMode: FONTS.includes(raw.fontMode) ? raw.fontMode : '',
        proseSize: SIZES.includes(raw.proseSize) ? raw.proseSize : '',
        proseColors: raw.proseColors ? normalizeProseColors(raw.proseColors) : null,
    };
}

export async function readLookFile(file) {
    if (file.size > 200_000) throw new Error('That file is too big for a look.');
    return parseLook(await file.text());
}

export function saveLookFile(parts) {
    const url = URL.createObjectURL(new Blob([lookToJson(parts)], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'elephanttavern-look.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}
