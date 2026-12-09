import path from 'node:path';

import {defineConfig} from 'vitest/config';

import {
  jestCompat,
  jestConditions,
  jestFailOnConsole,
  jestModuleNameMapper,
  pegjs,
} from './vitest/plugins.ts';
import pegjsTransform from './jest-pegjs-transform.js';

const root = path.resolve(import.meta.dirname, '../..');
const harness = path.join(import.meta.dirname, 'vitest');

export default defineConfig({
  root,
  // Prebundled packages import packages like react by bare name, which only
  // resolve from inside the project's node_modules.
  cacheDir: path.join(root, 'node_modules/.vite'),
  plugins: [
    jestModuleNameMapper(root),
    pegjs(code => pegjsTransform.process(code)),
    jestFailOnConsole(root),
    jestCompat(root, harness),
    jestConditions(),
  ],
  define: {'import.meta.hot': 'undefined'},
  oxc: {
    jsx: {runtime: 'automatic', importSource: '@emotion/react', development: false},
    // With verbatimModuleSyntax, Vite keeps imports that are only used as types,
    // which Jest drops. Some of them load import cycles.
    typescript: {onlyRemoveTypeImports: false},
  },
  resolve: {
    conditions: ['browser'],
    extensions: ['.js', '.ts', '.jsx', '.tsx', '.pegjs'],
  },
  ssr: {resolve: {conditions: ['browser'], externalConditions: ['browser']}},
  test: {
    include: [
      'static/{app,gsApp,gsAdmin}/**/*.{spec,test}.{js,jsx,ts,tsx}',
      'tests/js/**/*.{spec,test}.{js,jsx,ts,tsx}',
    ],
    globals: true,
    environment: 'jsdom',
    environmentOptions: {jsdom: {url: 'http://localhost/'}},
    env: {PUBLIC_URL: '', TZ: 'America/New_York'},
    passWithNoTests: true,
    setupFiles: [
      path.join(harness, 'setupJestEnvironment.ts'),
      path.join(harness, 'autoMocks.ts'),
      path.join(root, 'static/app/utils/silenceReactUnsafeWarnings.ts'),
      path.join(root, 'tests/js/getsentry-test/setup.ts'),
      path.join(root, 'tests/js/setup.ts'),
      path.join(root, 'tests/js/setupFramework.ts'),
    ],
    pool: 'vmForks',
    vmMemoryLimit: 1024 ** 3,
    // tests/js/sentry-test/jest-environment.cjs sets the same flag for Jest.
    execArgv: ['--retain-maps-for-n-gc=0'],
    clearMocks: true,
    testTimeout: 5000,
    hookTimeout: 5000,
    sequence: {hooks: 'list'},
    // Jest's snapshot files key tests differently, so Vitest keeps its own.
    resolveSnapshotPath: (testPath, extension) =>
      path.join(
        root,
        '.artifacts/vitest/snapshots',
        path.relative(root, testPath) + extension
      ),
    deps: {
      // Already the default, but vitest#12149's lazyImports turns it off.
      interopDefault: true,
      optimizer: {
        client: {
          enabled: true,
          // Don't add @testing-library/user-event: its bundle gets a second copy
          // of @testing-library/dom, which breaks act().
          include: ['framer-motion', '@sentry/react', '@sentry/core', '@sentry/browser'],
        },
      },
    },
  },
});
