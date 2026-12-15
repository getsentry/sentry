import {availableParallelism, totalmem} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

// oxlint-disable-next-line import/no-relative-parent-imports, import-js/no-relative-packages -- Share the local worker budget with test-ci.
import {getLocalWorkerLimit} from '../../scripts/jestLimits.js';

const root = path.resolve(import.meta.dirname, '../..');
/** @param {string} name */
const support = name => path.join(import.meta.dirname, 'rstest', name);
/** @param {string} name */
const mock = name => path.join(import.meta.dirname, 'sentry-test/mocks', name);

/** @type {import('@rstest/core').RstestConfig} */
const rstestConfig = {
  root,
  include: ['static/app/**/*.{spec,test}.{js,jsx,ts,tsx}'],
  globals: true,
  clearMocks: true,
  // External snapshot headers and nested test names differ between Jest and Rstest.
  resolveSnapshotPath(testPath, extension) {
    return path.join(
      path.dirname(testPath),
      '__rstest_snapshots__',
      path.basename(testPath) + extension
    );
  },
  // Jest runs sibling afterEach hooks in registration order (RTL cleanup first).
  sequence: {hooks: 'list'},
  pool: {
    type: 'vmForks',
    maxWorkers: getLocalWorkerLimit({cores: availableParallelism(), memory: totalmem()}),
    memoryLimit: '768MB',
    execArgv: ['--require', support('jsdom.cjs')],
  },
  performance: {
    buildCache: {
      cacheDirectory: path.join(root, '.cache/rstest'),
      buildDependencies: [support('jestLoader.cjs'), support('docsLoader.cjs')],
    },
  },
  testEnvironment: {
    name: 'jsdom',
    options: {url: 'http://localhost/', console: true},
    prebundle: false,
  },
  setupFiles: [
    support('globals.js'),
    'static/app/utils/silenceReactUnsafeWarnings.ts',
    fileURLToPath(import.meta.resolve('jest-canvas-mock')),
    'tests/js/getsentry-test/setup.ts',
    'tests/js/setup.ts',
    'tests/js/setupFramework.ts',
  ],
  resolve: {
    alias: {
      '@jest/globals': support('jestGlobals.cjs'),
      // Resolve the setup mock's requireActual and app imports to the same SDK build.
      '@sentry/react$': fileURLToPath(import.meta.resolve('@sentry/react')),
      '@sentry/scraps': [
        path.join(root, 'static/packages/scraps/src'),
        path.join(root, 'static/app/components/core'),
      ],
      sentry: path.join(root, 'static/app'),
      'sentry-test': path.join(root, 'tests/js/sentry-test'),
      'sentry-fixture': path.join(root, 'tests/js/fixtures'),
      'getsentry-test': path.join(root, 'tests/js/getsentry-test'),
      'sentry-locale': path.join(root, 'src/sentry/locale'),
    },
  },
  tools: {
    swc: {
      jsc: {
        experimental: {plugins: [['@swc/plugin-emotion', {}]]},
        transform: {react: {runtime: 'automatic', importSource: '@emotion/react'}},
      },
    },
    rspack(config, {rspack}) {
      config.module.rules ??= [];
      config.module.rules.unshift({
        test: /\.[jt]sx?$/,
        include: [path.join(root, 'static'), path.join(root, 'tests/js')],
        exclude: /node_modules/,
        enforce: 'pre',
        loader: support('jestLoader.cjs'),
      });
      config.module.rules.push(
        {
          test: /useLoadGettingStarted\.ts$/,
          enforce: 'pre',
          loader: support('docsLoader.cjs'),
        },
        {test: /\.pegjs$/, loader: path.join(root, 'build-utils/peggy-loader.ts')},
        {
          include: path.dirname(mock('svgMock.js')),
          test: /\.js$/,
          type: 'javascript/auto',
        }
      );
      /** @type {Array<[RegExp, string]>} */
      const replacements = [
        [/^(echarts|zrender)(\/|$)/, 'echartsMock.js'],
        [/\.svg$/, 'svgMock.js'],
        [/\.(css|less|png|gif|jpg|avif|webp|woff|mp4)$/, 'importStyleMock.js'],
        [/\/storyManifest\.generated$/, 'storyManifestMock.ts'],
      ];
      for (const [pattern, file] of replacements) {
        config.plugins.push(
          new rspack.NormalModuleReplacementPlugin(pattern, mock(file))
        );
      }
    },
  },
};

export default rstestConfig;
