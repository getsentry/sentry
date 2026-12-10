import {types} from 'node:util';

import {afterAll, type ExpectStatic} from 'vitest';

import {matchJestEach} from './jestEach.ts';
import {isProcedure, sharedInWorker, wrap} from './wrap.ts';

type Tester = Parameters<ExpectStatic['addEqualityTesters']>[0][number];
type Listener = (...args: any[]) => void;

// Node features that Vitest adds to jsdom, but Jest's jsdom doesn't have. React's
// scheduler uses MessageChannel if it exists, and jest-fetch-mock uses
// cross-fetch only if there's no native fetch.
const NODE_ONLY = [
  'BroadcastChannel',
  'ByteLengthQueuingStrategy',
  'CompressionStream',
  'CountQueuingStrategy',
  'CryptoKey',
  'DecompressionStream',
  'MessageChannel',
  'MessagePort',
  'PerformanceEntry',
  'PerformanceMark',
  'PerformanceMeasure',
  'PerformanceObserver',
  'PerformanceObserverEntryList',
  'PerformanceResourceTiming',
  'ReadableByteStreamController',
  'ReadableStream',
  'ReadableStreamBYOBReader',
  'ReadableStreamBYOBRequest',
  'ReadableStreamDefaultController',
  'ReadableStreamDefaultReader',
  'SubtleCrypto',
  'TextDecoderStream',
  'TextEncoderStream',
  'TransformStream',
  'TransformStreamDefaultController',
  'URLPattern',
  'WritableStream',
  'WritableStreamDefaultController',
  'WritableStreamDefaultWriter',
  'fetch',
  'Headers',
  'Request',
  'Response',
  // tests/js/setup.ts replaces these with setTimeout and clearTimeout.
  'setImmediate',
  'clearImmediate',
];

function isThenable(value: unknown): value is PromiseLike<unknown> {
  return (
    (typeof value === 'object' || typeof value === 'function') &&
    value !== null &&
    'then' in value &&
    typeof value.then === 'function'
  );
}

const isListener = (value: unknown): value is Listener => typeof value === 'function';

// Jest gives each file its own copy of process.env.
export function matchJestEnv() {
  const initial = sharedInWorker('env', () => ({...process.env}));
  for (const name of Object.keys(process.env)) {
    if (!Object.hasOwn(initial, name)) {
      delete process.env[name];
    }
  }
  Object.assign(process.env, initial);
}

const IPC_EVENTS = ['message', 'internalMessage', 'disconnect'];

const processListeners = () =>
  process
    .eventNames()
    .filter(event => typeof event !== 'string' || !IPC_EVENTS.includes(event))
    .flatMap(event =>
      process
        .rawListeners(event)
        .filter(isListener)
        .map(listener => ({event, listener}))
    );

// Jest gives each file its own `process`. Only remove what the last file added:
// the runner needs its own listeners to report unhandled errors.
export function matchJestProcessListeners() {
  const shared = sharedInWorker('listeners', () => ({
    leftover: [] as ReturnType<typeof processListeners>,
  }));
  for (const {event, listener} of shared.leftover) {
    process.removeListener(event, listener);
  }
  shared.leftover = [];
  const before = processListeners();
  afterAll(() => {
    shared.leftover = processListeners().filter(
      now => !before.some(old => old.event === now.event && old.listener === now.listener)
    );
  });
}

// Jest only waits for promises that hooks return. Vitest treats a returned
// function as cleanup, such as a mock from `() => mock.mockReset()`.
function matchJestHooks() {
  for (const name of ['beforeAll', 'beforeEach']) {
    type Hook = (hook: () => unknown, timeout?: number) => void;
    const current: Hook = Reflect.get(globalThis, name);
    const patched = wrap(current, original => (hook, timeout) => {
      if (hook.length > 0) {
        throw new Error(`${name} callbacks with arguments aren't supported`);
      }
      return original(() => {
        const result = hook();
        return isThenable(result) ? result.then(() => {}) : undefined;
      }, timeout);
    });
    Reflect.set(globalThis, name, patched);
  }
}

export function matchJestJsdomGlobals() {
  for (const name of NODE_ONLY) {
    Reflect.deleteProperty(globalThis, name);
    if (Reflect.get(globalThis, name) !== undefined) {
      throw new Error(`Could not remove the Node-only global ${name}`);
    }
  }
}

export function matchJestGlobals() {
  matchJestHooks();
  matchJestEach();
  Object.assign(globalThis, {
    fdescribe: describe.only,
    fit: it.only,
    xdescribe: describe.skip,
    xit: it.skip,
    xtest: it.skip,
  });
}

interface VirtualConsole {
  forwardTo: (target: Console) => void;
  on: (event: 'jsdomError', listener: (error: Error) => void) => void;
  removeAllListeners: () => void;
}

// Jest sends jsdom output to the console that tests spy on, and also logs each
// jsdom error itself.
export function matchJestJsdomConsole() {
  const virtualConsole: VirtualConsole | undefined = Reflect.get(
    globalThis,
    'jsdom'
  )?.virtualConsole;
  if (!virtualConsole) {
    throw new Error("Could not find jsdom's virtual console");
  }
  virtualConsole.removeAllListeners();
  virtualConsole.forwardTo(globalThis.console);
  virtualConsole.on('jsdomError', error => globalThis.console.error(error));
}

function findPrototypeWith(expect: ExpectStatic, name: string) {
  let prototype: Record<PropertyKey, unknown> | null = Object.getPrototypeOf(
    expect(undefined)
  );
  while (prototype && !Object.hasOwn(prototype, name)) {
    prototype = Object.getPrototypeOf(prototype);
  }
  return prototype;
}

// Jest's `.resolves` and `.rejects` return whatever the value's own then() returns.
// React's act() returns an object whose then() returns nothing, so in Jest, awaiting
// such an assertion doesn't wait for it. Waiting makes waitFor() overlap act() calls.
export function matchJestThenables(expect: ExpectStatic) {
  const settle = (
    name: string,
    object: PromiseLike<unknown>,
    negated: boolean
  ): Record<PropertyKey, unknown> =>
    new Proxy(
      {},
      {
        get(_, key) {
          if (key === 'not') {
            return settle(name, object, !negated);
          }
          if (key === 'then' || typeof key === 'symbol') {
            return;
          }
          return (...args: unknown[]) => {
            const check = (outcome: Promise<unknown>) => {
              const assertion = Reflect.get(expect(outcome), name);
              // Calling then() marks it as awaited. Vitest still reports failures.
              return Reflect.get(
                negated ? assertion.not : assertion,
                key
              )(...args).then((value: unknown) => value);
            };
            return object.then(
              value => check(Promise.resolve(value)),
              // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors
              error => check(Promise.reject(error))
            );
          };
        },
      }
    );
  for (const name of ['resolves', 'rejects']) {
    const prototype = findPrototypeWith(expect, name);
    const descriptor = prototype && Object.getOwnPropertyDescriptor(prototype, name);
    if (!prototype || !descriptor?.get) {
      throw new Error(`Could not find expect().${name}`);
    }
    const get = wrap(
      descriptor.get,
      original =>
        function (this: {__flags?: {object?: unknown}}) {
          if (!this.__flags) {
            throw new Error('Could not find the assertion flags');
          }
          const {object} = this.__flags;
          // `instanceof Promise` fails for promises from other VM contexts.
          return isThenable(object) && !types.isPromise(object)
            ? settle(name, object, false)
            : original.call(this);
        }
    );
    Object.defineProperty(prototype, name, {...descriptor, get});
  }
}

// Reused workers can share this list between files, and it can only grow.
function setEqualityTesters(expect: ExpectStatic, testers: Tester[]) {
  const shared = sharedInWorker('testers', () => ({testers, probe: {}, hits: 0}));
  shared.testers = testers;
  shared.probe = {};
  const isAdded = () => {
    shared.hits = 0;
    try {
      expect(shared.probe).toEqual({});
    } catch {
      // Only the hit count matters.
    }
    return shared.hits > 0;
  };
  if (!isAdded()) {
    expect.addEqualityTesters(
      testers.map(
        (_, index) =>
          function (a, b, customTesters) {
            if (a === shared.probe) {
              shared.hits++;
            }
            return shared.testers[index]!.call(this, a, b, customTesters);
          }
      )
    );
    if (!isAdded()) {
      throw new Error('Could not add the equality testers');
    }
  }
  if (shared.hits !== testers.length) {
    throw new Error(`Expected ${testers.length} equality testers, found ${shared.hits}`);
  }
}

export function matchJestEquality(expect: ExpectStatic) {
  let isStrict = false;
  const prototype = findPrototypeWith(expect, 'toStrictEqual');
  const toStrictEqual: unknown = prototype && Reflect.get(prototype, 'toStrictEqual');
  if (!prototype || !isProcedure(toStrictEqual)) {
    throw new Error('Could not find toStrictEqual');
  }
  Reflect.set(
    prototype,
    'toStrictEqual',
    wrap(
      toStrictEqual,
      original =>
        function (this: unknown, ...args: unknown[]) {
          isStrict = true;
          try {
            return original.apply(this, args);
          } finally {
            isStrict = false;
          }
        }
    )
  );
  setEqualityTesters(expect, [
    (a, b) => {
      if (!(a instanceof Error && b instanceof Error)) {
        return;
      }
      return a.message === b.message && (!isStrict || a.constructor === b.constructor);
    },
    // Jest treats trailing undefined items as missing.
    function (a, b, customTesters) {
      if (isStrict || !Array.isArray(a) || !Array.isArray(b) || a.length === b.length) {
        return;
      }
      const length = Math.max(a.length, b.length);
      const pad = (list: unknown[]) => Array.from({length}, (_, i) => list[i]);
      return this.equals(pad(a), pad(b), customTesters);
    },
  ]);
}
