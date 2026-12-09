import type {Temporal} from '@js-temporal/polyfill';

let installed: typeof Temporal | undefined;

/**
 * Provides a Temporal implementation for environments without a native one.
 * Call before anything formats a date.
 */
export function installTemporal(implementation: typeof Temporal) {
  installed = implementation;
}

/**
 * Resolved at call time so that @js-temporal/polyfill is only downloaded by
 * browsers without native Temporal.
 */
export function temporal(): typeof Temporal {
  return installed ?? (globalThis as unknown as {Temporal: typeof Temporal}).Temporal;
}
