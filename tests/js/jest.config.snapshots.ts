import path from 'node:path';
import process from 'node:process';
import {fileURLToPath} from 'node:url';

import type {Config} from '@jest/types';
import type {Options as SwcOptions} from '@swc/core';

const {CI, GITHUB_PR_SHA, GITHUB_PR_REF, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, SENTRY_DSN} =
  process.env;

// `GITHUB_PR_REF` is the head branch name on pull requests, but a fully qualified
// ref (`refs/heads/master`) on pushes. Normalize both down to a bare branch name
// for tagging. Keep the master check on the raw ref: only a push to master is
// `refs/heads/master`, so a pull request opened from a branch named `master`
// stays `ci:pull_request`.
const BRANCH = GITHUB_PR_REF?.replace(/^refs\/heads\//, '');
const IS_MASTER_BRANCH = GITHUB_PR_REF === 'refs/heads/master';

const rootDir = path.resolve(import.meta.dirname, '../..');

const swcConfig: SwcOptions = {
  isModule: true,
  module: {type: 'commonjs'},
  sourceMaps: 'inline',
  jsc: {
    target: 'esnext',
    parser: {syntax: 'typescript', tsx: true, dynamicImport: true},
    transform: {
      react: {runtime: 'automatic', importSource: '@emotion/react'},
      optimizer: {globals: {vars: {'import.meta.hot': 'undefined'}}},
    },
    experimental: {
      plugins: [
        [fileURLToPath(import.meta.resolve('@swc-contrib/mut-cjs-exports')), {}],
        [
          fileURLToPath(import.meta.resolve('@swc/plugin-emotion')),
          {sourceMap: false, autoLabel: 'never'},
        ],
      ],
    },
  },
};

/**
 * ESM packages that need to be transformed.
 */
const ESM_NODE_MODULES = [
  '@tanstack\\+form-core',
  '@tanstack\\+react-form',
  '@tanstack\\+react-store',
  'react-router@8\\.',
  '@remix-run\\+route-pattern',
  'cookie-es',
  'screenfull',
  'cbor2',
  'nuqs',
  'color',
  // App views reach these through shared components such as DetectorLink. Keep in
  // sync with createJestConfig.ts.
  'marked',
  '@sentry\\+sqlish',
  '@tanstack\\+(?:react-)?hotkeys@',
  // Lets svgTransform turn platformicons' SVGs into data URLs.
  'platformicons@',
];

const config: Config.InitialOptions = {
  rootDir,
  testTimeout: 30_000,
  cacheDirectory: '.cache/jest-snapshots',
  // testEnvironment and testMatch are the core differences between this and the main config
  testEnvironment: '<rootDir>/tests/js/sentry-test/jest-environment-node.cjs',
  testMatch: ['<rootDir>/static/**/*.snapshots.tsx'],
  testPathIgnorePatterns: ['/node_modules/', '<rootDir>/static/packages/scraps/'],
  // Coding agents check out nested git worktrees under .claude/worktrees/, each a
  // full copy of this repo. jest-haste-map crawls all of rootDir, so every manual
  // mock in static/ collides with its copies and the file that ends up backing
  // jest.mock() is decided by crawl order. Keep the module map to this checkout.
  modulePathIgnorePatterns: ['<rootDir>/\\.claude/'],
  testEnvironmentOptions: {
    sentryConfig: {
      init: {
        dsn: Boolean(CI) && Boolean(GITHUB_PR_REF) && SENTRY_DSN ? SENTRY_DSN : false,
        environment: CI ? (IS_MASTER_BRANCH ? 'ci:master' : 'ci:pull_request') : 'local',
        tracesSampleRate: CI ? 0.75 : 0,
        profilesSampleRate: 0,
        transportOptions: {keepAlive: true},
      },
      // Applied to the isolation scope, so these land on error events as well as
      // on the test suite and test transactions.
      tags: {
        'ci.branch': BRANCH,
        'ci.commit': GITHUB_PR_SHA,
        'ci.github_run_attempt': GITHUB_RUN_ATTEMPT,
        'ci.github_actions_run': `https://github.com/getsentry/sentry/actions/runs/${GITHUB_RUN_ID}`,
      },
    },
  },

  globalSetup: '<rootDir>/tests/js/sentry-test/snapshots/buildAppStylesheet.ts',
  setupFiles: ['<rootDir>/tests/js/sentry-test/snapshots/snapshot-setup.ts'],
  setupFilesAfterEnv: ['<rootDir>/tests/js/sentry-test/snapshots/snapshot-framework.ts'],

  resolver: '<rootDir>/tests/js/jestWorkspaceResolver.cjs',
  moduleNameMapper: {
    '^\\./storyManifest\\.generated$':
      '<rootDir>/tests/js/sentry-test/mocks/storyManifestMock.ts',
    '\\.(css|less|png|gif|jpg|woff|mp4)$':
      '<rootDir>/tests/js/sentry-test/mocks/importStyleMock.js',
    // The app falls back to core components until they move into scraps.
    '^@sentry/scraps/(.*)$': [
      '<rootDir>/static/packages/scraps/src/$1',
      '<rootDir>/static/app/components/core/$1',
    ],
    '^sentry-locale/(.*)': '<rootDir>/src/sentry/locale/$1',
    '^sentry-images/(.*\\.svg)$': '<rootDir>/static/images/$1',
    // platformicons requires its icons by relative path and renders them in <img>.
    '^\\.\\./(svg(?:_80x80)?/.+\\.svg)$': '<rootDir>/node_modules/platformicons/$1',
    '\\.(svg)$': '<rootDir>/tests/js/sentry-test/mocks/svgMock.js',
    '^echarts/(.*)': '<rootDir>/tests/js/sentry-test/mocks/echartsMock.js',
    '^zrender/(.*)': '<rootDir>/tests/js/sentry-test/mocks/echartsMock.js',

    // @sentry/sqlish is ESM-only with `exports` that only define `import`
    // conditions. Jest's CJS resolver can't follow them without explicit mapping.
    '^@sentry/sqlish/react$': '<rootDir>/node_modules/@sentry/sqlish/dist/react.js',
    '^@sentry/sqlish$': '<rootDir>/node_modules/@sentry/sqlish/dist/index.js',
  },

  transform: {
    '\\.svg$': '<rootDir>/tests/js/sentry-test/snapshots/svgTransform.js',
    '^.+\\.[mc]?[jt]sx?$': [fileURLToPath(import.meta.resolve('@swc/jest')), swcConfig],
    '^.+\\.pegjs?$': '<rootDir>/tests/js/jest-pegjs-transform.js',
  },
  transformIgnorePatterns: [
    ESM_NODE_MODULES.length
      ? `/node_modules/.pnpm/(?!${ESM_NODE_MODULES.join('|')})`
      : '/node_modules/',
  ],

  moduleFileExtensions: ['js', 'ts', 'jsx', 'tsx', 'pegjs'],
};

export default config;
