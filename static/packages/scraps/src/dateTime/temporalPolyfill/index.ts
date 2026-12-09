import {Temporal} from '@js-temporal/polyfill';

import {installTemporal} from '../temporal';

/**
 * Kept out of the dateTime entry point so the polyfill stays in its own chunk.
 * Import this module dynamically when `Temporal` is missing.
 */
export function installTemporalPolyfill() {
  installTemporal(Temporal);
}
