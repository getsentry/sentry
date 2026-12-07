/* eslint-disable import/no-nodejs-modules */
import path from 'node:path';

/**
 * Where `buildAppStylesheet` writes the app's `entrypoints/sentry.css` and the
 * assets it references, laid out like the production `dist/` directory.
 */
export const APP_STYLESHEET_DIR = path.resolve(
  import.meta.dirname,
  '../../../../.cache/jest-snapshots/app-stylesheet'
);

export const APP_STYLESHEET_PATH = '/entrypoints/sentry.css';
