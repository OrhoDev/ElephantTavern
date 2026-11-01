/**
 * Maps SillyTavern's root-absolute `/scripts/macros.js` import onto the
 * stub written beside the downloaded extension. Browser hosts resolve that
 * URL from the site origin. Node treats a leading slash as a filesystem path.
 */

export async function resolve(specifier, context, nextResolve) {
    const normalized = String(specifier).replaceAll('\\', '/');
    if (normalized === '/scripts/macros.js') {
        const url = process.env.ST_MACROS_URL;
        if (!url) {
            throw new Error('ST_MACROS_URL is not set');
        }
        return { url, shortCircuit: true };
    }
    return nextResolve(specifier, context);
}
