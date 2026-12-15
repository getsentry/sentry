const runner = Reflect.get(globalThis, 'rs');
Object.assign(globalThis, {
  jest: {
    ...runner,
    /** @param {number} testTimeout */
    setTimeout(testTimeout) {
      runner.setConfig({testTimeout, hookTimeout: testTimeout});
    },
    /** @param {FakeTimersConfig} [options] */
    useFakeTimers({advanceTimers, ...options} = {}) {
      return runner.useFakeTimers({
        ...options,
        shouldAdvanceTime: Boolean(advanceTimers),
        ...(typeof advanceTimers === 'number' && {advanceTimeDelta: advanceTimers}),
      });
    },
  },
});
globalThis.__zod_globalConfig = {jitless: true};

// Match Jest's jsdom environment. Node's Request makes relative mock routes
// absolute, so let jest-fetch-mock supply the browser fetch primitives.
for (const key of ['fetch', 'Response', 'Request', 'Headers']) {
  Reflect.deleteProperty(globalThis, key);
}

// Jest discovers these package mocks under static/app automatically.
jest.mock('prismjs', () => jest.requireActual('sentry/__mocks__/prismjs'));
jest.mock('react-date-range', () =>
  jest.requireActual('sentry/__mocks__/react-date-range')
);
