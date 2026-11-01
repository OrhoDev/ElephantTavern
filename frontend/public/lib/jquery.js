/**
 * ESM wrapper around the UMD jQuery loaded from /lib/jquery.min.js.
 * Bundled ST extensions that `import $ from '/lib/jquery.js'` get a real `$`.
 */
const jq = globalThis.jQuery;
export const jQuery = jq;
export const $ = jq;
export default jq;
