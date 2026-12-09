import type {FieldDefinition} from './types';

/**
 * Like `{...base, ...override}`, but keeps accessors (the lazily loaded `desc` of
 * conventions definitions) instead of reading them.
 */
export function extendFieldDefinition(
  base: FieldDefinition,
  override: Partial<FieldDefinition>
): FieldDefinition {
  return Object.defineProperties(
    {},
    {
      ...Object.getOwnPropertyDescriptors(base),
      ...Object.getOwnPropertyDescriptors(override),
    }
  ) as FieldDefinition;
}

export function applyAttributeSearchFieldOverrides(
  definitions: Record<string, FieldDefinition>,
  overrides: Record<string, Partial<FieldDefinition>>
): Record<string, FieldDefinition> {
  const result = {...definitions};
  for (const [key, override] of Object.entries(overrides)) {
    const base = result[key];
    if (!base) {
      continue;
    }
    result[key] = extendFieldDefinition(base, override);
  }
  return result;
}
