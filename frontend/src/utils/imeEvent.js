/** True while an input method (Japanese, Chinese, Korean…) is still composing a word. */
export function isImeComposing(e) {
    return Boolean(e?.nativeEvent?.isComposing || e?.isComposing || e?.keyCode === 229);
}
