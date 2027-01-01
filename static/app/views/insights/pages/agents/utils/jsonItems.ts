/**
 * Parsing for span attributes that hold JSON items, e.g. evaluations,
 * extractions and memory records.
 */

import {z} from 'zod';

/**
 * Matches anything, so it goes last in a union as the fallback for an entry
 * that's present with the wrong type.
 */
export const invalidEntrySchema = z
  .unknown()
  .transform(value => ({kind: 'invalid' as const, value}));

/**
 * Parses a JSON attribute into its items, or null when it isn't valid JSON. A
 * value that isn't an array becomes the only item.
 */
export function parseJsonItems(raw: unknown): unknown[] | null {
  if (typeof raw !== 'string') {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [parsed];
  } catch {
    return null;
  }
}

/**
 * Parses a JSON attribute and returns its first item matching `schema`.
 */
export function findJsonItem<T extends z.ZodType>(
  raw: unknown,
  schema: T
): z.output<T> | null {
  for (const item of parseJsonItems(raw) ?? []) {
    const result = schema.safeParse(item);
    if (result.success) {
      return result.data;
    }
  }
  return null;
}
