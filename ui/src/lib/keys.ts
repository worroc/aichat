// Enter to send, shared by the composer and the answer box.

/** A phone or tablet: its on-screen keyboard has no Shift+Enter, so Enter must add a line there. */
function touchFirst(): boolean {
  return window.matchMedia?.("(pointer: coarse)").matches ?? false;
}

/** Whether this key press should send the text: Enter without Shift, on a device with a real
 * keyboard, and not the Enter that confirms a character an input method (Japanese, Chinese, …)
 * is still composing. Safari ends the composition before that keydown, so isComposing is already
 * false there; keyCode 229 still marks it. */
export function isSendKey(e: React.KeyboardEvent): boolean {
  if (e.key !== "Enter" || e.shiftKey) return false;
  if (e.nativeEvent.isComposing || e.keyCode === 229) return false;
  return !touchFirst();
}

export function sendHint(extra = ""): string {
  return touchFirst() ? `Tap Send to send${extra}` : `Enter to send, Shift+Enter for a new line${extra}`;
}
