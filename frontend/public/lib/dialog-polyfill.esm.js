/**
 * ESM stand-in for SillyTavern's /lib/dialog-polyfill.esm.js.
 * Native HTMLDialogElement is used when the browser already has it.
 */
export function registerDialog(dialog) {
    if (!dialog || typeof dialog.showModal === "function") return dialog;
    dialog.show = function show() {
        this.setAttribute("open", "");
    };
    dialog.showModal = function showModal() {
        this.setAttribute("open", "");
        this.setAttribute("data-et-modal", "1");
    };
    dialog.close = function close(returnValue) {
        if (returnValue !== undefined) this.returnValue = returnValue;
        this.removeAttribute("open");
        this.removeAttribute("data-et-modal");
        this.dispatchEvent?.(new Event("close"));
    };
    return dialog;
}

const dialogPolyfill = { registerDialog };
export default dialogPolyfill;
