import type {Mock, VitestUtils} from 'vitest';

type Procedure = (...args: any[]) => any;

const isConstructible = (fn: unknown) =>
  typeof fn !== 'function' || Object.hasOwn(fn, 'prototype');

// Jest lets any mock be called with `new`. Arrow functions can't be constructed,
// so run them inside a regular function.
function constructible(fn: Procedure | undefined): Procedure {
  // Jest mocks with no implementation return undefined, even spies.
  if (fn === undefined) {
    return function () {};
  }
  if (isConstructible(fn)) {
    return fn;
  }
  return function (this: unknown, ...args: unknown[]) {
    return fn.apply(this, args);
  };
}

const patched = new WeakSet<Mock>();

function patchMock<T extends Mock>(mock: T): T {
  if (patched.has(mock)) {
    return mock;
  }
  patched.add(mock);
  const {mockImplementation, mockImplementationOnce} = mock;
  return Object.assign(mock, {
    mockImplementation: (fn?: Procedure) =>
      mockImplementation.call(mock, constructible(fn)),
    mockImplementationOnce: (fn?: Procedure) =>
      mockImplementationOnce.call(mock, constructible(fn)),
    mockReturnValue: (value: unknown) =>
      mockImplementation.call(
        mock,
        constructible(() => value)
      ),
    mockReturnValueOnce: (value: unknown) =>
      mockImplementationOnce.call(
        mock,
        constructible(() => value)
      ),
  });
}

const FAKEABLE = [
  'setTimeout',
  'clearTimeout',
  'setInterval',
  'clearInterval',
  'requestAnimationFrame',
  'cancelAnimationFrame',
  'requestIdleCallback',
  'cancelIdleCallback',
  'queueMicrotask',
  'performance',
  'Date',
  'Intl',
  'Temporal',
] as const;

interface JestTimerOptions {
  advanceTimers?: boolean | number;
  doNotFake?: string[];
  now?: number | Date;
  timerLimit?: number;
}

// Jest fakes everything it can. `nextTick` is left out because Node needs it to
// talk to Vitest's child processes.
function timerOptions({
  advanceTimers,
  doNotFake = [],
  now,
  timerLimit,
}: JestTimerOptions = {}): Parameters<VitestUtils['useFakeTimers']>[0] {
  const toFake: Array<(typeof FAKEABLE)[number] | 'hrtime'> = FAKEABLE.filter(
    name => Reflect.get(globalThis, name) !== undefined && !doNotFake.includes(name)
  );
  if (!doNotFake.includes('hrtime')) {
    toFake.push('hrtime');
  }
  return {
    toFake,
    loopLimit: timerLimit ?? 100_000,
    shouldAdvanceTime: Boolean(advanceTimers),
    ...(typeof advanceTimers === 'number' ? {advanceTimeDelta: advanceTimers} : {}),
    ...(now === undefined ? {} : {now}),
  };
}

export function createJestGlobal(api: VitestUtils): VitestUtils {
  const spies = new Set<{isInstalled: () => boolean; spy: Mock}>();
  let isResettingAll = false;

  // A reset spy returns undefined in Jest, but calls the real function in Vitest.
  const silence = (spy: Mock) => spy.mockImplementation(constructible(undefined));

  function spyOn(
    object: Record<PropertyKey, unknown>,
    key: PropertyKey,
    accessType?: 'get' | 'set'
  ): Mock {
    const spy: Mock = patchMock(
      accessType === undefined
        ? Reflect.apply(api.spyOn, api, [object, key])
        : Reflect.apply(api.spyOn, api, [object, key, accessType])
    );
    if (![...spies].some(entry => entry.spy === spy)) {
      const {mockReset} = spy;
      const isInstalled = () => {
        const descriptor = Object.getOwnPropertyDescriptor(object, key);
        const current = accessType ? descriptor?.[accessType] : descriptor?.value;
        return current === spy || (!accessType && Reflect.get(object, key) === spy);
      };
      spies.add({spy, isInstalled});
      spy.mockReset = () => {
        const installed = isInstalled();
        mockReset.call(spy);
        // Vitest loops over its mocks here, and silencing one re-registers it.
        if (installed && !isResettingAll) {
          silence(spy);
        }
        return spy;
      };
    }
    return spy;
  }

  const overrides: Partial<Record<keyof VitestUtils, unknown>> = {
    // Set the implementation afterwards so a reset clears it, as in Jest.
    fn(implementation?: Procedure) {
      const mock = patchMock(api.fn());
      return implementation === undefined
        ? mock
        : mock.mockImplementation(implementation);
    },
    spyOn,
    useFakeTimers(options?: JestTimerOptions) {
      api.useFakeTimers(timerOptions(options));
      return Reflect.get(globalThis, 'jest');
    },
    resetAllMocks() {
      const installed = [...spies].filter(entry => entry.isInstalled());
      isResettingAll = true;
      try {
        api.resetAllMocks();
      } finally {
        isResettingAll = false;
      }
      installed.forEach(entry => silence(entry.spy));
      return Reflect.get(globalThis, 'jest');
    },
  };
  return new Proxy(api, {
    get(target, key) {
      if (Object.hasOwn(overrides, key)) {
        return Reflect.get(overrides, key);
      }
      const value = Reflect.get(target, key);
      return typeof value === 'function' ? value.bind(target) : value;
    },
  });
}
