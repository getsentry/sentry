const ORIGINAL = Symbol.for('sentry.vitest.original');

export function isProcedure(value: unknown): value is (...args: any[]) => unknown {
  return typeof value === 'function';
}

function isOriginalOf<T>(value: unknown, current: T): value is T {
  return typeof value === typeof current;
}

// Reused workers can share the patched object between files. Wrapping an earlier
// file's wrapper would add work for each file and keep old VM contexts in memory.
export function wrap<T extends (...args: any[]) => unknown>(
  current: T,
  createWrapper: (original: T) => T
): T {
  const stored: unknown = Reflect.get(current, ORIGINAL);
  const original = isOriginalOf(stored, current) ? stored : current;
  return Object.assign(createWrapper(original), {[ORIGINAL]: original});
}

// Vitest's VM pools give each file a new global, but files in a worker share `process`.
export function sharedInWorker<T>(name: string, create: () => T): T {
  const key = Symbol.for(`sentry.vitest.${name}`);
  if (!Reflect.has(process, key)) {
    Reflect.set(process, key, create());
  }
  return Reflect.get(process, key);
}
