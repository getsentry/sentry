import {unparseCsv} from 'sentry/utils/unparseCsv';

import type {
  BillingPackage,
  IntervalKey,
  LineItem,
  PerInterval,
  RateTier,
} from 'admin/views/billingPackages/types';

const FIELDS = [
  'Package UID',
  'Package',
  'Availability',
  'Line item',
  'Line item UID',
  'Unit',
  'Tier kind',
  'Interval',
  'Volume or start',
  'Total price (cents)',
  'Price per added unit per month (cents)',
  'Price per unit (cents)',
];

const INTERVALS: Array<[IntervalKey, string]> = [
  ['1', 'monthly'],
  ['12', 'annual'],
];

type TierKind =
  | 'base'
  | 'pool'
  | 'reserved'
  | 'payg'
  // A shared-pool member's PAYG: starts count the units used after the budget is spent.
  | 'payg_after_pool'
  | 'uncapped'
  | 'drawdown';

/** Line item, Line item UID, Unit. */
type ItemCells = [name: string, uid: string, unit: string];

/**
 * The rows of one tier, one per interval the package sells, without the
 * package's cells. Totals are integer cents and per-unit prices exact decimal
 * strings, so the type of a price picks its column.
 */
function tierRows(
  item: ItemCells,
  kind: TierKind,
  volume: number | undefined,
  prices: PerInterval<number | string>,
  addedUnitPrice: string | null = null
): string[][] {
  return INTERVALS.flatMap(([key, interval]) => {
    const price = prices[key];
    if (price === undefined) {
      return [];
    }
    return [
      [
        ...item,
        kind,
        interval,
        volume === undefined ? '' : String(volume),
        typeof price === 'number' ? String(price) : '',
        // A per-month price: next to an annual total it would read as an annual rate.
        interval === 'monthly' ? (addedUnitPrice ?? '') : '',
        typeof price === 'string' ? price : '',
      ],
    ];
  });
}

function lineItemRows(lineItem: LineItem): string[][] {
  const item: ItemCells = [lineItem.name, lineItem.uid, lineItem.unitName];
  const rates = (kind: TierKind, tiers: RateTier[]) =>
    tiers.flatMap(tier => tierRows(item, kind, tier.start, tier.unitPriceCents));
  return [
    ...lineItem.reservedTiers.flatMap(tier =>
      tierRows(item, 'reserved', tier.volume, tier.priceCents, tier.addedUnitPriceCents)
    ),
    ...rates(lineItem.sharedPool ? 'payg_after_pool' : 'payg', lineItem.paygTiers),
    ...rates('uncapped', lineItem.uncappedTiers),
    ...rates('drawdown', lineItem.drawdownTiers),
  ];
}

/**
 * The packages as a long CSV: one row per tier and interval, with base prices
 * and shared pools as rows of their own. Exact decimal prices are written as
 * sent.
 */
export function billingPackagesCsv(packages: BillingPackage[]): string {
  const data = packages.flatMap(pkg =>
    [
      ...tierRows(['', '', ''], 'base', undefined, pkg.basePriceCents),
      // The pool's volume is the budget it buys, in cents.
      ...pkg.sharedPools.flatMap(pool =>
        tierRows([pool.name, '', 'cents'], 'pool', pool.budgetCents, pool.priceCents)
      ),
      ...pkg.lineItems.flatMap(lineItemRows),
    ].map(row => [pkg.uid, pkg.adminTitle, pkg.availability, ...row])
  );
  return unparseCsv({fields: FIELDS, data});
}

export function billingPackagesCsvFilename(region: string, now: Date): string {
  return `Billing_Packages_${region}_${now.toISOString().replace(/[:.]/g, '-')}.csv`;
}
