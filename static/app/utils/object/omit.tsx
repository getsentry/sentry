type Omitted<T, K extends PropertyKey> = string extends K
  ? string extends keyof T
    ? T
    : Partial<T>
  : Omit<T, K>;

export function omit<T, K extends PropertyKey>(
  object: T | null | undefined,
  keys: readonly K[]
): Omitted<T, K> {
  const result = {...object};

  for (const key of keys) {
    Reflect.deleteProperty(result, key);
  }

  return result as Omitted<T, K>;
}
