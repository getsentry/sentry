import {expect, vi} from 'vitest';

import {
  matchJestEnv,
  matchJestEquality,
  matchJestGlobals,
  matchJestJsdomConsole,
  matchJestProcessListeners,
  matchJestThenables,
} from './jestEnvironment.ts';
import {createJestGlobal} from './jestGlobal.ts';

matchJestEnv();
matchJestProcessListeners();
matchJestGlobals();
matchJestJsdomConsole();
Error.stackTraceLimit = 100;
Object.assign(globalThis, {
  __zod_globalConfig: {jitless: true},
  // Testing Library and the jest-* packages look for a `jest` global.
  jest: createJestGlobal(vi),
});
matchJestEquality(expect);
matchJestThenables(expect);

await import('jest-canvas-mock');
