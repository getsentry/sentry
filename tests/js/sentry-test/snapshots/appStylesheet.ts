/**
 * Where `buildAppStylesheet` writes the app's `entrypoints/sentry.css` and the
 * assets it references, laid out like the production `dist/` directory.
 */
export const APP_STYLESHEET_DIR = new URL(
  '../../../../.cache/jest-snapshots/app-stylesheet/',
  import.meta.url
);

export const APP_STYLESHEET = 'entrypoints/sentry.css';
