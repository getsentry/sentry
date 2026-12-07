const IS_PROXY = Symbol('IS_PROXY');

type Local = Record<string, any> | undefined;

export class MetaProxy {
  private local: Local;

  constructor(local: Local) {
    this.local = local;
  }

  get<T extends Record<string, unknown>>(
    obj: T | T[],
    prop: Extract<keyof T, string> | typeof IS_PROXY,
    receiver: T
  ): any {
    // this is how  we can determine if current `obj` is a proxy
    if (prop === IS_PROXY) {
      return true;
    }

    const value = Reflect.get(obj, prop, receiver);
    if (!Reflect.has(obj, prop) || typeof value !== 'object' || value === null) {
      return value;
    }

    // This is so we don't create a new Proxy from an object that is
    // already a proxy. Otherwise we can get into very deep recursive calls
    if (Reflect.get(obj, IS_PROXY, receiver)) {
      return value;
    }

    // Make sure we apply proxy to all children (objects and arrays)
    // Do we need to check for annotated inside of objects?
    return new Proxy(value, new MetaProxy(this.local?.[prop]));
  }
}

export function withMeta<T>(event: T): T {
  if (!event) {
    return event;
  }

  // Return unproxied `event` if browser does not support `Proxy`
  if (window.Proxy === undefined || window.Reflect === undefined) {
    return event;
  }

  // withMeta returns a type that is supposed to be 100% compatible with its
  // input type. Proxy typing on typescript is not really functional enough to
  // make this work without casting.
  //
  // https://github.com/microsoft/TypeScript/issues/20846
  return new Proxy(event, new MetaProxy((event as any)._meta)) as T;
}
