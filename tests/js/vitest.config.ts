import path from 'node:path';

import type {Alias} from 'vite';
import {defineConfig, type TestProjectInlineConfiguration} from 'vitest/config';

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

// Jest's CommonJS runtime adds `node` to each environment's own conditions.
const BROWSER = ['browser', 'node'];
const NODE = ['node', 'node-addons'];

// tests/js/bin/test.mjs sets these for the app and the oxlint plugins.
const SENTRY_TEST_ENV = {PUBLIC_URL: '', TZ: 'America/New_York'};

const EXTENSIONS = ['.js', '.ts', '.jsx', '.tsx', '.pegjs'];

const pegjsPlugin = () => pegjs(code => pegjsTransform.process(code));

const oxc = (importSource: string) => ({
  jsx: {runtime: 'automatic' as const, importSource, development: false},
  // With verbatimModuleSyntax, Vite keeps imports that are only used as types,
  // which Jest drops. Some of them load import cycles.
  typescript: {onlyRemoveTypeImports: false},
});

const sharedTest = {
  globals: true,
  pool: 'vmForks',
  environmentOptions: {jsdom: {url: 'http://localhost/'}},
  clearMocks: true,
  testTimeout: 5000,
  hookTimeout: 5000,
  sequence: {hooks: 'list'},
} satisfies TestProjectInlineConfiguration['test'];

interface WorkspaceOptions {
  conditions: string[];
  directory: string;
  environment: 'jsdom' | 'node';
  include: string;
  alias?: Alias[];
  env?: Record<string, string>;
  importSource?: string;
  mapModules?: boolean;
  setupFile?: string;
}

// These workspaces have their own Jest configs, which use none of the app's setup files.
function workspace({
  alias = [],
  conditions,
  env,
  directory,
  environment,
  importSource = 'react',
  include,
  mapModules = false,
  setupFile,
}: WorkspaceOptions): TestProjectInlineConfiguration {
  return {
    root,
    define: {'import.meta.hot': 'undefined'},
    plugins: [
      ...(mapModules ? [jestModuleNameMapper(root)] : []),
      pegjsPlugin(),
      jestCompat(root, harness),
      jestConditions(conditions),
    ],
    oxc: oxc(importSource),
    resolve: {alias, extensions: EXTENSIONS},
    test: {
      ...sharedTest,
      name: path.basename(directory),
      include: [`${directory}/${include}`],
      environment,
      env,
      setupFiles: [
        path.join(harness, 'setupJestEnvironment.ts'),
        ...(setupFile ? [path.join(root, directory, setupFile)] : []),
      ],
    },
  };
}

const app: TestProjectInlineConfiguration = {
  root,
  define: {'import.meta.hot': 'undefined'},
  plugins: [
    jestModuleNameMapper(root),
    pegjsPlugin(),
    jestFailOnConsole(root),
    jestCompat(root, harness),
    // The suite-wide comparison with Jest ran with `browser` only; `node` is untested.
    jestConditions(['browser']),
  ],
  oxc: oxc('@emotion/react'),
  resolve: {extensions: EXTENSIONS},
  test: {
    ...sharedTest,
    name: 'app',
    include: [
      'static/{app,gsApp,gsAdmin}/**/*.{spec,test}.{js,jsx,ts,tsx}',
      'tests/js/**/*.{spec,test}.{js,jsx,ts,tsx}',
    ],
    environment: 'jsdom',
    env: SENTRY_TEST_ENV,
    setupFiles: [
      path.join(harness, 'setupJestEnvironment.ts'),
      path.join(harness, 'setupCanvas.ts'),
      path.join(harness, 'autoMocks.ts'),
      path.join(root, 'static/app/utils/silenceReactUnsafeWarnings.ts'),
      path.join(root, 'tests/js/getsentry-test/setup.ts'),
      path.join(root, 'tests/js/setup.ts'),
      path.join(root, 'tests/js/setupFramework.ts'),
    ],
    // tests/js/sentry-test/jest-environment.cjs sets the same flag for Jest.
    execArgv: ['--retain-maps-for-n-gc=0'],
    deps: {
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
};

export default defineConfig({
  root,
  test: {
    passWithNoTests: true,
    vmMemoryLimit: 1024 ** 3,
    // Jest's snapshot files key tests differently, so Vitest keeps its own.
    resolveSnapshotPath: (testPath: string, extension: string) =>
      path.join(
        root,
        '.artifacts/vitest/snapshots',
        path.relative(root, testPath) + extension
      ),
    projects: [
      app,
      workspace({
        directory: 'static/packages/scraps',
        include: 'src/**/*.spec.{ts,tsx}',
        environment: 'jsdom',
        conditions: BROWSER,
        importSource: '@emotion/react',
        setupFile: 'test/env/setup.ts',
        alias: [
          {
            find: /^@sentry\/scraps\/(.*)$/,
            replacement: path.join(root, 'static/packages/scraps/src/$1'),
          },
        ],
      }),
      workspace({
        directory: 'static/packages/icons',
        include: 'src/**/*.spec.tsx',
        environment: 'jsdom',
        conditions: BROWSER,
        setupFile: 'test/setup.ts',
      }),
      workspace({
        directory: 'static/packages/search-syntax',
        include: 'src/**/*.spec.ts',
        environment: 'node',
        conditions: NODE,
      }),
      ...['static/oxlint/eslintPluginScraps', 'static/oxlint/eslintPluginSentry'].map(
        directory =>
          workspace({
            directory,
            include: '**/*.spec.{js,jsx,ts,tsx}',
            environment: 'node',
            conditions: NODE,
            env: SENTRY_TEST_ENV,
            mapModules: true,
          })
      ),
    ],
  },
});
