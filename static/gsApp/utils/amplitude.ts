type AmplitudeModule = typeof import('@amplitude/analytics-browser');

let amplitude: Promise<AmplitudeModule> | undefined;

/**
 * Resolves the first time the user interacts with the page, or when the page
 * is hidden or left, so queued events still get a chance to be sent.
 */
function waitForInteraction(): Promise<void> {
  return new Promise(resolve => {
    const controller = new AbortController();
    const options = {capture: true, passive: true, signal: controller.signal};
    const done = () => {
      controller.abort();
      resolve();
    };

    window.addEventListener('pointerdown', done, options);
    window.addEventListener('keydown', done, options);
    // Reading a page by scrolling it is the most common session without a
    // click or key press
    window.addEventListener('wheel', done, options);
    window.addEventListener('pagehide', done, options);
    document.addEventListener(
      'visibilitychange',
      () => {
        if (document.visibilityState === 'hidden') {
          done();
        }
      },
      options
    );
  });
}

/**
 * Queues `callback` to run with the Amplitude SDK, which is only fetched once
 * the user interacts with the page. Callbacks run in the order they were
 * queued, so pass any timestamps in explicitly instead of letting Amplitude
 * determine them.
 */
export function withAmplitude(
  callback: (amplitude: AmplitudeModule) => void
): Promise<void> {
  amplitude ??= waitForInteraction()
    .then(() => import('@amplitude/analytics-browser'))
    .catch(error => {
      // Let the next call fetch the chunk again instead of dropping every
      // event for the rest of the session
      amplitude = undefined;
      throw error;
    });

  return amplitude.then(callback, () => {});
}
