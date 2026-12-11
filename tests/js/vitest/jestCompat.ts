type Namespace = Record<PropertyKey, unknown>;

function isObjectLike(value: unknown): value is Namespace {
  return value !== null && (typeof value === 'object' || typeof value === 'function');
}

const copies = new WeakMap<Namespace, Namespace>();

// ESM namespaces are read-only, but Jest's exports can be spied on. Reuse one
// copy per module so that every caller sees the same spies.
function writable(namespace: Namespace) {
  const copy = copies.get(namespace) ?? {...namespace, __esModule: true};
  copies.set(namespace, copy);
  return copy;
}

// Jest gives CommonJS consumers `module.exports`; ESM namespaces keep it in `default`.
function actual(namespace: Namespace) {
  const {default: value} = namespace;
  if (!isObjectLike(value)) {
    return writable(namespace);
  }
  const named = Object.keys(namespace).filter(
    key => key !== 'default' && key !== 'module.exports'
  );
  const isCommonJs =
    'module.exports' in namespace ||
    (named.length > 0 && named.every(key => value[key] === namespace[key]));
  return isCommonJs ? value : writable(namespace);
}

function toExports(result: unknown): Namespace {
  if (!isObjectLike(result)) {
    return {default: result};
  }
  if (result.__esModule) {
    return result;
  }
  // Copy descriptors, not values: factories often return getters for variables
  // that are only initialized after the factory runs.
  const exports: Namespace = Object.defineProperties(
    {},
    Object.fromEntries(
      Object.entries(Object.getOwnPropertyDescriptors(result)).filter(
        ([, descriptor]) => descriptor.enumerable
      )
    )
  );
  if (!Object.hasOwn(exports, 'default')) {
    exports.default = 'default' in result ? result.default : result;
  }
  return exports;
}

// Jest reads missing exports as undefined, but Vitest throws unless `in` finds them.
function factory(result: unknown) {
  return new Proxy(toExports(result), {
    has: (target, key) => key !== 'then' || key in target,
  });
}

export const __jestCompat = {actual, factory};
