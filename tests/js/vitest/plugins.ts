import fs from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';

import type {Plugin} from 'vite';

import {transformJest} from './jestTransform.ts';

const EXTENSIONS = ['.js', '.ts', '.jsx', '.tsx', '.pegjs'];

function resolveFile(base: string) {
  return [
    base,
    ...EXTENSIONS.map(ext => base + ext),
    ...EXTENSIONS.map(ext => path.join(base, `index${ext}`)),
  ].find(file => fs.statSync(file, {throwIfNoEntry: false})?.isFile());
}

// Same order as moduleNameMapper in tests/js/createJestConfig.ts.
function createMappings(root: string) {
  const mocks = path.join(root, 'tests/js/sentry-test/mocks');
  const exact = (target: string) => (): string | undefined => target;
  const mappings: Array<[RegExp, (match: RegExpExecArray) => string | undefined]> = [
    [
      /\.(css|less|png|gif|jpg|avif|webp|woff|mp4)$/,
      exact(path.join(mocks, 'importStyleMock.js')),
    ],
    [
      /^(sentry\/stories|\.)\/storyManifest\.generated$/,
      exact(path.join(root, 'tests/js/sentry-test/mocks/storyManifestMock.ts')),
    ],
    [
      /^@sentry\/scraps\/(.*)$/,
      ([, rest]) =>
        resolveFile(path.join(root, 'static/packages/scraps/src', rest!)) ??
        resolveFile(path.join(root, 'static/app/components/core', rest!)),
    ],
    [
      /^sentry-locale\/(.*)/,
      ([, rest]) => resolveFile(path.join(root, 'src/sentry/locale', rest!)),
    ],
    [/\.(svg)$/, exact(path.join(mocks, 'svgMock.js'))],
    [/^echarts(?:\/.*)?$/, exact(path.join(mocks, 'echartsMock.js'))],
    [/^zrender\/(.*)/, exact(path.join(mocks, 'echartsMock.js'))],
    [
      /^@sentry\/sqlish\/react$/,
      exact(path.join(root, 'node_modules/@sentry/sqlish/dist/react.js')),
    ],
    [
      /^@sentry\/sqlish$/,
      exact(path.join(root, 'node_modules/@sentry/sqlish/dist/index.js')),
    ],
  ];
  return (source: string) => {
    for (const [pattern, target] of mappings) {
      const match = pattern.exec(source);
      if (match) {
        const file = target(match);
        if (!file) {
          throw new Error(`No file found for mapped import ${source}`);
        }
        return file;
      }
    }
    return;
  };
}

export function jestModuleNameMapper(root: string): Plugin {
  const map = createMappings(root);
  return {name: 'sentry:jest-module-name-mapper', enforce: 'pre', resolveId: map};
}

// Vite and Vitest add `node` and `development` (which selects different Emotion
// builds), so each project sets its conditions itself.
export function jestConditions(conditions: string[]): Plugin {
  return {
    name: 'sentry:jest-conditions',
    enforce: 'post',
    configResolved(config) {
      for (const resolve of [
        config.resolve,
        config.ssr.resolve,
        ...Object.values(config.environments).map(env => env.resolve),
      ]) {
        if (resolve) {
          resolve.conditions = conditions;
          resolve.externalConditions = conditions;
        }
      }
    },
  };
}

export function pegjs(jestTransform: (code: string) => {code: string}): Plugin {
  return {
    name: 'sentry:pegjs',
    transform(code, id) {
      if (!/\.pegjs$/.test(id)) {
        return null;
      }
      const prefix = 'module.exports = ';
      const compiled = jestTransform(code).code;
      if (!compiled.startsWith(prefix)) {
        throw new Error(`Unexpected output from jest-pegjs-transform for ${id}`);
      }
      // Jest's CommonJS interop exposes the parser as the default export and its properties as named exports.
      return {
        code: `const parser = ${compiled.slice(prefix.length)};
export default parser;
const __parse = parser.parse, __SyntaxError = parser.SyntaxError, __StartRules = parser.StartRules;
export {__parse as parse, __SyntaxError as SyntaxError, __StartRules as StartRules};`,
        map: null,
      };
    },
  };
}

const FAIL_ON_CONSOLE = '\0jest-fail-on-console';

export function jestFailOnConsole(root: string): Plugin {
  const require = createRequire(path.join(root, 'tests/js/package.json'));
  return {
    name: 'sentry:jest-fail-on-console',
    enforce: 'pre',
    resolveId: source =>
      source === 'jest-fail-on-console' ? FAIL_ON_CONSOLE : undefined,
    load(id) {
      if (id !== FAIL_ON_CONSOLE) {
        return null;
      }
      // Node would load the package itself, and its `@jest/globals` import throws outside Jest.
      return replaceExactlyOnce(
        fs.readFileSync(require.resolve('jest-fail-on-console'), 'utf8'),
        'jest-fail-on-console',
        [
          [
            `const { afterEach, beforeAll, beforeEach, expect } = require("@jest/globals");`,
            `const { afterEach, beforeAll, beforeEach, expect } = globalThis;`,
          ],
          [`const util = require('util')`, `import util from 'node:util';`],
          [`module.exports = init`, `export default init;`],
        ]
      );
    },
  };
}

function replaceExactlyOnce(
  code: string,
  file: string,
  replacements: Array<[from: string, to: string]>
) {
  return replacements.reduce((result, [from, to]) => {
    if (result.split(from).length !== 2) {
      throw new Error(`Expected exactly one match in ${file}: ${from.slice(0, 60)}`);
    }
    return result.replace(from, () => to);
  }, code);
}

// Jest checks `require.cache` to decide whether modal and toast cleanup is
// needed, which ESM module runners don't fill. The modules report themselves instead.
const SOURCE_EDITS: Record<string, Array<[from: string, to: string]>> = {
  'tests/js/setup.ts': [
    [
      `  if (require.resolve('@sentry/scraps/modal') in require.cache) {
    jest
      .requireActual<typeof import('@sentry/scraps/modal')>('@sentry/scraps/modal')
      .closeModal();
  }`,
      '  globalThis.__vitestLoadedModules?.closeModal?.();',
    ],
    [
      `  if (require.resolve('@sentry/scraps/toast') in require.cache) {
    const {toast} =
      jest.requireActual<typeof import('@sentry/scraps/toast')>('@sentry/scraps/toast');
    act(() => void toast.dismiss());
  }`,
      `  const loadedToast = globalThis.__vitestLoadedModules?.toast;
  if (loadedToast) act(() => void loadedToast.dismiss());`,
    ],
  ],
  // Vitest reports unhandled rejections itself, and this listener would hide them.
  'tests/js/setupFramework.ts': [
    [
      `process.on('unhandledRejection', reason => {
  // eslint-disable-next-line no-console
  console.error(reason);
});`,
      '',
    ],
  ],
};

const APPENDED: Record<string, string> = {
  'static/packages/scraps/src/modal/state.ts':
    '\n;(globalThis.__vitestLoadedModules ??= {}).closeModal = closeModal;\n',
  'static/packages/scraps/src/toast/toastApi.tsx':
    '\n;(globalThis.__vitestLoadedModules ??= {}).toast = toast;\n',
};

// Route map specs read import paths from the source of lazy-load functions,
// and Vite renames import(). Keep the original call in a comment.
const LAZY_IMPORT =
  /(\bmake(?:LazyloadComponent)?\(\s*\(\)\s*=>\s*)import\(\s*(['"][^'"]+['"])/g;

function applySourceEdits(code: string, file: string) {
  const result = code.replace(LAZY_IMPORT, (match, before, specifier, offset) => {
    const lineStart = code.lastIndexOf('\n', offset) + 1;
    // A nested comment would end the comment this example is in.
    if (/^\s*(\*|\/\/|\/\*)/.test(code.slice(lineStart, offset + 1))) {
      return match;
    }
    return `${before}import(/* import(${specifier}) */ ${specifier}`;
  });
  return (
    replaceExactlyOnce(result, file, SOURCE_EDITS[file] ?? []) + (APPENDED[file] ?? '')
  );
}

export function jestCompat(root: string, harness: string): Plugin {
  for (const file of [...Object.keys(SOURCE_EDITS), ...Object.keys(APPENDED)]) {
    if (!fs.existsSync(path.join(root, file))) {
      throw new Error(`Source edit for a file that doesn't exist: ${file}`);
    }
  }
  const runtime = path.join(harness, 'jestCompat.ts');
  return {
    name: 'sentry:jest-compat',
    enforce: 'pre',
    transform(code, id) {
      const file = id.split('?')[0]!;
      if (
        !file.startsWith(`${root}/`) ||
        file.includes('/node_modules/') ||
        !/\.[jt]sx?$/.test(file)
      ) {
        return null;
      }
      const edited = applySourceEdits(code, path.relative(root, file));
      const result = transformJest(edited, file, runtime);
      if (result) {
        return result;
      }
      return edited === code ? null : {code: edited, map: null};
    },
  };
}
