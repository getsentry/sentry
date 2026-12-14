/**
 * Returns true for browsers driven by automation (CI, synthetic monitors,
 * crawlers). Worker registration in these browsers fails with errors we can't
 * act on, such as a worker script response that has no MIME type. Only
 * self-reported signals are used; this is not meant to catch automation that
 * hides itself.
 */
export function isHeadlessBrowser(): boolean {
  return navigator.webdriver || /HeadlessChrome/.test(navigator.userAgent);
}

/**
 * Returns true if the Service Worker API is available and accessible in the
 * current context.
 *
 * Accessing `navigator.serviceWorker` throws a SecurityError in sandboxed
 * iframes that lack the `allow-same-origin` flag, even though the `'in'`
 * operator reports the property as present. This helper catches that error
 * and returns false instead of propagating it.
 *
 * Headless browsers are reported as unsupported so they skip registration and
 * every feature that depends on the worker.
 */
export function isServiceWorkerSupported(): boolean {
  if (isHeadlessBrowser()) {
    return false;
  }
  try {
    return 'serviceWorker' in navigator && Boolean(navigator.serviceWorker);
  } catch (error) {
    // When browser APIs throw security-related errors, they throw a DOMException
    // object with its name property set to "SecurityError" (and historically, a
    // code property of 18).
    if (error instanceof DOMException && error.name === 'SecurityError') {
      return false;
    }
    throw error;
  }
}
