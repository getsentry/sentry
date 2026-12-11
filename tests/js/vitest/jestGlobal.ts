import {afterAll, type Mock, type VitestUtils} from 'vitest';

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

// Jest warns and does nothing when these run without fake timers; Vitest throws,
// or fakes Date for setSystemTime.
const TIMER_CONTROLS = [
  'advanceTimersByTime',
  'advanceTimersByTimeAsync',
  'advanceTimersToNextFrame',
  'advanceTimersToNextTimer',
  'advanceTimersToNextTimerAsync',
  'getTimerCount',
  'runAllTicks',
  'runAllTimers',
  'runAllTimersAsync',
  'runOnlyPendingTimers',
  'runOnlyPendingTimersAsync',
  'setSystemTime',
  'setTimerTickMode',
] as const;

const REAL_TIMERS_WARNING =
  'A function to advance timers was called but the timers APIs are not replaced with fake timers. ' +
  'Call `jest.useFakeTimers()` in this test file or enable fake timers for all tests by setting ' +
  "'fakeTimers': {'enableGlobally': true} in Jest configuration file.";

function realTimerControls(api: VitestUtils) {
  return Object.fromEntries(
    TIMER_CONTROLS.map(name => [
      name,
      (...args: unknown[]) => {
        if (api.isFakeTimers()) {
          return Reflect.apply(api[name], api, args);
        }
        globalThis.console.warn(REAL_TIMERS_WARNING);
        if (name === 'getTimerCount') {
          return 0;
        }
        return name.endsWith('Async') ? Promise.resolve() : undefined;
      },
    ])
  );
}

interface ReplacedProperty {
  replaceValue: (value: unknown) => ReplacedProperty;
  restore: () => void;
}

function findDescriptor(object: Record<PropertyKey, unknown>, key: PropertyKey) {
  let current: unknown = object;
  while (current !== null && current !== undefined) {
    const descriptor = Object.getOwnPropertyDescriptor(current, key);
    if (descriptor) {
      return descriptor;
    }
    current = Object.getPrototypeOf(current);
  }
  return null;
}

export function createJestGlobal(api: VitestUtils): VitestUtils {
  const spies = new Set<{isInstalled: () => boolean; spy: Mock}>();
  const replaced = new Map<
    Record<PropertyKey, unknown>,
    Map<PropertyKey, ReplacedProperty>
  >();
  let isResettingAll = false;

  function replaceProperty(
    object: Record<PropertyKey, unknown>,
    key: PropertyKey,
    value: unknown
  ): ReplacedProperty {
    const existing = replaced.get(object)?.get(key);
    if (existing) {
      return existing.replaceValue(value);
    }
    const descriptor = findDescriptor(object, key);
    if (!descriptor?.configurable) {
      throw new Error(`Cannot replace ${String(key)}: it is missing or not configurable`);
    }
    if (descriptor.get || descriptor.set || typeof descriptor.value === 'function') {
      throw new Error(`Cannot replace ${String(key)}: use jest.spyOn instead`);
    }
    const isOwn = Object.hasOwn(object, key);
    const property: ReplacedProperty = {
      replaceValue(next) {
        object[key] = next;
        return property;
      },
      restore() {
        if (isOwn) {
          object[key] = descriptor.value;
        } else {
          delete object[key];
        }
        replaced.get(object)?.delete(key);
      },
    };
    replaced.set(object, (replaced.get(object) ?? new Map()).set(key, property));
    return property.replaceValue(value);
  }

  const restoreReplaced = () =>
    [...replaced.values()].forEach(properties =>
      [...properties.values()].forEach(property => property.restore())
    );
  // Files in a worker share `process`, which specs replace properties on.
  afterAll(restoreReplaced);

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

  const overrides: Partial<
    Record<
      keyof VitestUtils | 'isolateModules' | 'replaceProperty' | 'setTimeout',
      unknown
    >
  > = {
    // Set the implementation afterwards so a reset clears it, as in Jest.
    fn(implementation?: Procedure) {
      const mock = patchMock(api.fn());
      return implementation === undefined
        ? mock
        : mock.mockImplementation(implementation);
    },
    ...realTimerControls(api),
    spyOn,
    replaceProperty,
    restoreAllMocks() {
      api.restoreAllMocks();
      restoreReplaced();
      return Reflect.get(globalThis, 'jest');
    },
    setTimeout(timeout: number) {
      api.setConfig({testTimeout: timeout, hookTimeout: timeout});
      return Reflect.get(globalThis, 'jest');
    },
    isolateModules() {
      throw new Error(
        'jest.isolateModules needs synchronous module loading, which Vitest only has from vitest#12149'
      );
    },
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
