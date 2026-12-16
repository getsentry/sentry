export function pick<T, K extends PropertyKey>(
  object: T | null | undefined,
  keys: readonly K[]
): string extends K ? Partial<T> : Pick<T, Extract<K, keyof T>> {
  const result: Record<PropertyKey, unknown> = {};

  if (object) {
    for (const key of keys) {
      if (Reflect.has(object, key)) {
        result[key] = Reflect.get(object, key);
      }
    }
  }

  return result as string extends K ? Partial<T> : Pick<T, Extract<K, keyof T>>;
}
