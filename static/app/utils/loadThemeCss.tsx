/**
 * Loads the Scraps variables, which only theme variants organizations use. It sets
 * `color-scheme` on :root, so loading it for everyone would override the
 * `color-scheme` meta tag for users outside the flag.
 */
export function loadThemeCss(): Promise<unknown> {
  return import('@sentry/scraps/variables.css');
}
