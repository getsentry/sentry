/**
 * Runs `callback` once the browser is idle, or after `timeout` ms at the
 * latest. Returns a function that cancels the pending call.
 */
export function runWhenIdle(callback: () => void, timeout: number): () => void {
  // Safari does not ship requestIdleCallback
  if (typeof window.requestIdleCallback === 'function') {
    const handle = window.requestIdleCallback(callback, {timeout});
    return () => window.cancelIdleCallback(handle);
  }

  const handle = window.setTimeout(callback, 1);
  return () => window.clearTimeout(handle);
}
