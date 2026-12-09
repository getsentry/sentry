/**
 * Runs `callback` the first time the user does something on the page. Returns
 * a function that cancels the pending call.
 *
 * `scroll` is left out on purpose: it also fires for scrolling done by code
 * while the page loads. Scrolling by hand is covered by the other events.
 */
export function onFirstInteraction(callback: () => void): () => void {
  const controller = new AbortController();
  const options = {capture: true, passive: true, signal: controller.signal};
  const run = () => {
    controller.abort();
    callback();
  };

  window.addEventListener('pointerdown', run, options);
  window.addEventListener('keydown', run, options);
  window.addEventListener('wheel', run, options);
  window.addEventListener('touchstart', run, options);

  return () => controller.abort();
}
