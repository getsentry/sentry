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

interface Row {
  interval: string;
  kind: TierKind;
  addedUnitPrice?: string | null;
  item?: {name: string; uid: string; unit: string};
  totalPrice?: number;
  unitPrice?: string;
  volume?: number;
}

/** One row per interval the package sells. */
function perInterval<T>(
  prices: PerInterval<T>,
  toRow: (price: T, interval: string) => Row
): Row[] {
  return INTERVALS.flatMap(([key, interval]) => {
    const price = prices[key];
    return price === undefined ? [] : [toRow(price, interval)];
  });
}

function lineItemRows(lineItem: LineItem): Row[] {
  const item = {name: lineItem.name, uid: lineItem.uid, unit: lineItem.unitName};
  const rates = (kind: TierKind, tiers: RateTier[]) =>
    tiers.flatMap(tier =>
      perInterval(tier.unitPriceCents, (unitPrice, interval) => ({
        kind,
        interval,
        item,
        volume: tier.start,
        unitPrice,
      }))
    );
  return [
    ...lineItem.reservedTiers.flatMap(tier =>
      perInterval(tier.priceCents, (totalPrice, interval) => ({
        kind: 'reserved',
        interval,
        item,
        volume: tier.volume,
        totalPrice,
        // A per-month price: next to an annual total it would read as an annual rate.
        addedUnitPrice: interval === 'monthly' ? tier.addedUnitPriceCents : undefined,
      }))
    ),
    ...rates(lineItem.sharedPool ? 'payg_after_pool' : 'payg', lineItem.paygTiers),
    ...rates('uncapped', lineItem.uncappedTiers),
    ...rates('drawdown', lineItem.drawdownTiers),
  ];
}

function packageRows(pkg: BillingPackage): Row[] {
  return [
    ...perInterval(pkg.basePriceCents, (totalPrice, interval) => ({
      kind: 'base',
      interval,
      totalPrice,
    })),
    ...pkg.sharedPools.flatMap(pool =>
      perInterval(pool.priceCents, (totalPrice, interval) => ({
        kind: 'pool',
        interval,
        // The pool's volume is the budget it buys, in cents.
        item: {name: pool.name, uid: '', unit: 'cents'},
        volume: pool.budgetCents,
        totalPrice,
      }))
    ),
    ...pkg.lineItems.flatMap(lineItemRows),
  ];
}

/**
 * The packages as a long CSV: one row per tier and interval, with base prices
 * and shared pools as rows of their own. Exact decimal prices are written as
 * sent.
 */
export function billingPackagesCsv(packages: BillingPackage[]): string {
  const data = packages.flatMap(pkg =>
    packageRows(pkg).map(row => [
      pkg.uid,
      pkg.adminTitle,
      pkg.availability,
      row.item?.name ?? '',
      row.item?.uid ?? '',
      row.item?.unit ?? '',
      row.kind,
      row.interval,
      row.volume === undefined ? '' : String(row.volume),
      row.totalPrice === undefined ? '' : String(row.totalPrice),
      row.addedUnitPrice ?? '',
      row.unitPrice ?? '',
    ])
  );
  return unparseCsv({fields: FIELDS, data});
}

export function billingPackagesCsvFilename(region: string, now: Date): string {
  return `Billing_Packages_${region}_${now.toISOString().replace(/[:.]/g, '-')}.csv`;
}
