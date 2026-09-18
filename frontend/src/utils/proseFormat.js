/** @deprecated Prefer proseMarkers.js. Kept so old imports still resolve. */

export { DEFAULT_PROSE_MARKERS as DEFAULT_PROSE_FORMAT } from './proseMarkers';

export const PROSE_FORMAT_OPTIONS = [
    { label: 'Asterisks (SillyTavern)', value: 'asterisk' },
    { label: 'Novel', value: 'novel' },
    { label: 'Script', value: 'script' },
];

export function normalizeProseFormat(raw) {
    const v = String(raw || '').trim().toLowerCase();
    if (v === 'novel' || v === 'script') return v;
    return 'asterisk';
}
