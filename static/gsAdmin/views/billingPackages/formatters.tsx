import type {RateTier} from 'admin/views/billingPackages/types';
import {displayPriceWithCents} from 'getsentry/utils/billing';

/** Shown for a price that does not exist, such as an interval a package does not sell. */
export const DASH = '–';

const PLAIN_DECIMAL = /^(\d+)(?:\.(\d+))?$/;

/**
 * Shows an exact decimal string of cents as dollars, digit for digit:
 * "0.03625" is "$0.0003625" and "24.999984" is "$0.24999984". A missing price
 * is a dash.
 *
 * It moves the decimal point in the string instead of dividing a float, which
 * would print 0.3001 cents as 0.0030009999999999998 dollars, and it keeps every
 * digit instead of rounding to a fixed number of them.
 */
export function formatUnitPriceCents(cents: string | null | undefined): string {
  if (cents === null || cents === undefined) {
    return DASH;
  }
  const match = PLAIN_DECIMAL.exec(cents);
  if (!match) {
    return cents;
  }
  const [, whole = '0', fraction = ''] = match;
  const padded = whole.padStart(3, '0');
  // A BigInt keeps every digit of whole dollars too many for a Number.
  const dollars = BigInt(padded.slice(0, -2)).toLocaleString('en-US');
  const dollarFraction = `${padded.slice(-2)}${fraction}`
    .replace(/0+$/, '')
    .padEnd(2, '0');
  return `$${dollars}.${dollarFraction}`;
}

/** Shows integer cents as dollars ("$29.00"), or a dash when not sold. */
export function formatPriceCents(cents: number | undefined): string {
  return cents === undefined ? DASH : displayPriceWithCents({cents});
}

const UNIT_NAMES: Record<string, [singular: string, plural: string]> = {
  hour: ['hour', 'hours'],
  credit: ['credit', 'credits'],
};

/** Shows a volume in display units: "50,000", "5 GB", "1 hour", "500 credits". */
export function formatVolume(volume: number, unitName: string): string {
  const amount = volume.toLocaleString('en-US');
  if (unitName === 'count') {
    return amount;
  }
  const names = UNIT_NAMES[unitName];
  const unit = names ? names[volume === 1 ? 0 : 1] : unitName;
  return `${amount} ${unit}`;
}

/** The lowest per-unit price of any tier and interval, as sent. */
export function lowestUnitPriceCents(tiers: RateTier[]): string | undefined {
  let lowest: string | undefined;
  for (const tier of tiers) {
    for (const price of Object.values(tier.unitPriceCents)) {
      // Number() only orders the prices; the string is what gets shown.
      if (lowest === undefined || Number(price) < Number(lowest)) {
        lowest = price;
      }
    }
  }
  return lowest;
}
