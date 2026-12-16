/**
 * The response of `/_admin/cells/$region/billing-packages/`, a mirror of
 * getsentry's `SerializedBillingPackages`.
 *
 * Totals are integer cents. Per-unit prices are exact decimal strings in cents
 * per display unit ("0.03625", "24.999984"), so they are never parsed into
 * floats for display.
 */

/** Month interval: "1" is monthly, "12" is annual. */
export type IntervalKey = '1' | '12';

/** One entry per interval the package sells; a missing key is not sold. */
export type PerInterval<T> = Partial<Record<IntervalKey, T>>;

export type Availability =
  | 'on_sale'
  | 'on_sale_to_existing_generation'
  | 'enterprise'
  | 'sponsored'
  | 'existing_customers_only';

type SeerBilling = 'seats' | 'credits' | 'legacy_budget' | 'none';

type BillingType = 'invoice_cycle' | 'reserved_only' | 'credit_only';

export interface BillingPackagesResponse {
  packages: BillingPackage[];
  /** billing.platform.package.seer_credits.enabled in the region that answered. */
  seerCreditsEnabled: boolean;
}

export interface BillingPackage {
  /** Staff name, unique ("AM3 Team, Legacy Seer"). */
  adminTitle: string;
  availability: Availability;
  basePriceCents: PerInterval<number>;
  catalogs: CatalogEntry[];
  intervals: number[];
  isDefaultTrial: boolean;
  isEnterprise: boolean;
  lineItems: LineItem[];
  seerBilling: SeerBilling;
  sharedPools: SharedPool[];
  /** Lower-cased SponsoredType names whose package is this one. */
  sponsorships: string[];
  /** Customer-facing title ("Team"). */
  title: string;
  uid: string;
  /** Informational only; not the same as being for sale. */
  userSelectable: boolean;
  vercelId: string | null;
}

interface CatalogEntry {
  acquisition: 'self_serve' | 'unspecified';
  catalog: string;
  isDefault: boolean;
  isFree: boolean;
}

export interface LineItem {
  billingType: BillingType;
  /** Shared-pool members only: price per unit drawn from the pool. */
  drawdownTiers: RateTier[];
  /** Included volume in display units; null when unlimited. */
  included: number | null;
  isOptionalAddOn: boolean;
  isUnlimited: boolean;
  key: string;
  /** Plural display name ("Errors"). */
  name: string;
  paygTiers: RateTier[];
  /** Empty for shared-pool members. */
  reservedTiers: ReservedTier[];
  /** Name of the shared pool this item draws on. */
  sharedPool: string | null;
  singularName: string;
  uid: string;
  uncappedTiers: RateTier[];
  /** "count", "GB", "hour", "credit", ... */
  unitName: string;
}

interface ReservedTier {
  /**
   * (monthly total - previous monthly total) / (volume - previous volume), per month,
   * rounded to five decimal places of a cent as checkout shows it.
   */
  addedUnitPriceCents: string | null;
  /** Total for the term of each interval. */
  priceCents: PerInterval<number>;
  volume: number;
}

export interface RateTier {
  /** The rate applies from here to the next tier's start, in display units. */
  start: number;
  /** Exact decimal string, cents per display unit. */
  unitPriceCents: PerInterval<string>;
}

export interface SharedPool {
  /** What the pool buys. */
  budgetCents: number;
  memberUids: string[];
  name: string;
  /** What the pool costs per interval. */
  priceCents: PerInterval<number>;
}
