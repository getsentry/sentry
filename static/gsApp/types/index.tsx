import type {StripeConstructor} from '@stripe/stripe-js';

import type {DATA_CATEGORY_INFO} from 'sentry/constants';
import type {DataCategory, DataCategoryInfo} from 'sentry/types/core';
import type {Project} from 'sentry/types/project';

declare global {
  interface Window {
    /**
     * Google analytics
     */
    ga: any;
    /**
     * Reload agent
     */
    ra: any;
    /**
     * Bing
     */
    uetq: any;
    /**
     * Stripe SDK
     */
    Stripe?: StripeConstructor;
    /**
     * Pendo which is used to render guides
     */
    pendo?: any; // TODO: use types package
  }

  namespace React {
    interface DOMAttributes<T> {
      // Keep T referenced because declaration merging requires this to exactly match React's generic.
      'data-test-id'?: string | (T & never);
    }
  }
}

/**
 * Allows for declaration merging, so getsentry can add additional properties
 * to Sentry interfaces.
 */
declare module 'sentry/types/system' {
  interface Config {
    'getsentry.amplitudeApiKey'?: string;
    'getsentry.googleMapsApiKey'?: string;
    'getsentry.stripePublishKey'?: string;
  }
}

export type EventBucket = {
  events: number;
  price: number;
  onDemandPrice?: number;
  /**
   * Available in performance plans
   */
  unitPrice?: number;
};

export enum PlanName {
  DEVELOPER = 'Developer',
  TEAM = 'Team',
  BUSINESS = 'Business',
  TEAM_BUNDLE = 'Team Bundle',
  BUSINESS_BUNDLE = 'Business Bundle',
  TEAM_SPONSORED = 'Sponsored Team',
  BUSINESS_SPONSORED = 'Sponsored Business',
  ENTERPRISE_BUSINESS = 'Enterprise (Business)',
}

export enum CheckoutType {
  STANDARD = 'standard',
  BUNDLE = 'bundle',
}

export enum ReservedBudgetCategoryType {
  DYNAMIC_SAMPLING = 'dynamicSampling',
  SEER = 'seer',
}

export type ReservedBudgetCategory = {
  /**
   * The API name of the budget
   */
  apiName: ReservedBudgetCategoryType;
  /**
   * the categories that are included in the budget
   */
  dataCategories: DataCategory[];
  /**
   * Default budget for the category, in cents
   */
  defaultBudget: number | null;
  /**
   * Whether the budget is fixed or variable
   */
  isFixed: boolean;
  /**
   * Display name of the budget
   */
  name: string;
  /**
   * The name of the product associated with the budget
   */
  productName: string;
};

export enum AddOnCategory {
  SEER = 'seer',
  LEGACY_SEER = 'legacySeer',
}

export type AddOnCategoryInfo = {
  apiName: AddOnCategory;
  dataCategories: DataCategory[];
  name: string;
  order: number;
  productName: string;
};

export type AddOn = AddOnCategoryInfo & {
  /**
   * Whether the subscription has bought the add-on
   */
  enabled: boolean;
  /**
   * Whether the subscription can buy the add-on
   */
  isAvailable: boolean;
};

type AddOns = Partial<Record<AddOnCategory, AddOn>>;

type RetentionSettings = {downsampled: number | null; standard: number | null};

/**
 * A billing platform package's line item. The platform counterpart of a plan
 * category and its display name.
 */
export type PlanLineItem = {
  plural: string;
  uid: string;
  /**
   * The line item's units, in which its reserved volumes are entered
   */
  units: UnitInfo;
};

/**
 * A billing platform UnitInfo
 */
export type UnitInfo = {
  /**
   * The BaseUnit name without its prefix, e.g. "byte"
   */
  baseUnit: string;
  fullName: string;
  /**
   * Base units per unit, e.g. 1e9 bytes per GB
   */
  multiplier: number;
  name: string;
};

/**
 * A billing platform package's shared pool, the counterpart of a reserved
 * budget type. It's reserved as a monthly budget in cents, and its line items
 * take a reserved cost-per-event.
 */
export type SharedLineItemPool = {lineItemUids: string[]; plural: string; uid: string};

/**
 * A line item of a billing platform contract. Quantities are in the line
 * item's units, and null when unlimited.
 */
export type SubscriptionLineItem = {
  /**
   * Active unit grants
   */
  free: number | null;
  hasRemainingCapacity: boolean;
  isEnabled: boolean;
  /**
   * The line item's own pay-as-you-go cap in cents, if it has one
   */
  paygBudget: number | null;
  /**
   * Pay-as-you-go spend this period, in cents
   */
  paygSpend: number;
  /**
   * The rate card's reservation. Shared pool members are reserved through their pool.
   */
  reserved: number | null;
  softCapType: 'ON_DEMAND' | 'TRUE_FORWARD' | null;
  uid: string;
  usage: number;
  /**
   * Only with billing access. Cents per billing period.
   */
  customPrice?: number | null;
  /**
   * Only with billing access
   */
  paygCpe?: number | null;
};

/**
 * A shared pool of a billing platform contract, the counterpart of a reserved
 * budget. Amounts are in cents.
 */
export type SharedLineItem = {
  free: number;
  /**
   * Keyed by line item uid
   */
  lineItems: Record<string, ReservedBudgetMetricHistory>;
  reserved: number;
  reservedSpend: number;
  uid: string;
  /**
   * Only with billing access
   */
  customPrice?: number | null;
};

export type Plan = {
  addOnCategories: Partial<Record<AddOnCategory, AddOnCategoryInfo>>;
  allowOnDemand: boolean;
  availableReservedBudgetTypes: Partial<
    Record<ReservedBudgetCategoryType, ReservedBudgetCategory>
  >;
  basePrice: number;
  billingInterval: 'monthly' | 'annual';
  budgetTerm: 'pay-as-you-go' | 'on-demand';
  /**
   * Data categories on the plan (errors, transactions, etc.)
   */
  categories: DataCategory[];
  dashboardLimit: number;
  hasOnDemandModes: boolean;
  id: string;
  /**
   * Whether the plan is treated as enterprise in the UI (display name,
   * upsell suppression, provisioning).
   */
  isEnterprise: boolean;
  maxMembers: number | null;
  metricDetectorLimit: number;
  name: string;
  onDemandCategories: DataCategory[];
  planCategories: Partial<Record<DataCategory, EventBucket[]>>;

  retentionDays: number;
  totalPrice: number;
  trialPlan: string | null;
  userSelectable: boolean;
  categoryDisplayNames?: Partial<
    Record<
      DataCategory | string,
      {plural: string; singular: string; unitType?: 'microCents'}
    >
  >;
  /**
   * The package's line items, in display order. Only on billing platform plans.
   */
  lineItems?: PlanLineItem[];
  /**
   * The package's shared pools. Only on billing platform plans.
   */
  sharedLineItemPools?: SharedLineItemPool[];
};

type PendingChanges = {
  customPrice: number | null;
  customPricePcss: number | null;
  customPrices: Partial<Record<DataCategory, number | null>>;
  effectiveDate: string;
  onDemandBudgets: PendingOnDemandBudgets | null;
  onDemandEffectiveDate: string;
  onDemandMaxSpend: number;
  plan: string;
  planDetails: Plan;
  planName: string;
  reserved: Partial<Record<DataCategory, number | null>>;
  reservedBudgets: PendingReservedBudget[];
  reservedCpe: Partial<Record<DataCategory, number | null>>;
};

type GDPRDetails = {
  dpoAddress: string;
  dpoEmail: string;
  dpoName: string;
  dpoPhone: string;
  euRepAddress: string;
  euRepEmail: string;
  euRepName: string;
  euRepPhone: string;
};

type Partner = {
  externalId: string;
  isActive: boolean;
  name: string;
  partnership: {displayName: string; id: string; supportNote: string};
};

export enum BillingType {
  CREDIT_CARD = 'credit card',
  INVOICED = 'invoiced',
  PARTNER = 'partner',
}

export enum OnDemandBudgetMode {
  SHARED = 'shared',
  PER_CATEGORY = 'per_category',
}

export type SharedOnDemandBudget = {
  budgetMode: OnDemandBudgetMode.SHARED;
  sharedMaxBudget: number;
};

type SharedOnDemandBudgetWithSpends = SharedOnDemandBudget & {onDemandSpendUsed: number};

export type PerCategoryOnDemandBudget = {
  budgetMode: OnDemandBudgetMode.PER_CATEGORY;
  budgets: Partial<Record<DataCategory, number>>;
};

type PerCategoryOnDemandBudgetWithSpends = PerCategoryOnDemandBudget & {
  usedSpends: Partial<Record<DataCategory, number>>;
};

export type OnDemandBudgets = SharedOnDemandBudget | PerCategoryOnDemandBudget;

type OnDemandBudgetsEnabled = {enabled: boolean};

type OnDemandBudgetsWithSpends =
  | SharedOnDemandBudgetWithSpends
  | PerCategoryOnDemandBudgetWithSpends;

export type SubscriptionOnDemandBudgets = OnDemandBudgetsEnabled &
  OnDemandBudgetsWithSpends;

export type PendingOnDemandBudgets = OnDemandBudgetsEnabled & OnDemandBudgets;

export type ProductTrial = {
  category: DataCategory;
  isStarted: boolean;
  reasonCode: number;
  betaOptInStatus?: boolean;
  endDate?: string;
  lengthDays?: number;
  startDate?: string;
};

export type Subscription = {
  accountBalance: number;
  billingInterval: 'monthly' | 'annual';
  // billingPeriod varies between 1-12 months. if you're looking for the monthly usage interval, use onDemandPeriodStart
  billingPeriodEnd: string;

  billingPeriodStart: string;
  canCancel: boolean;
  canSelfServe: boolean;
  canTrial: boolean;

  cancelAtPeriodEnd: boolean;
  /**
   * Current history per data category
   */
  categories: Partial<Record<DataCategory, BillingMetricHistory>>;
  customPrice: number | null;
  customPricePcss: number | null;
  // Event details
  dateJoined: string;
  effectiveRetentions: Partial<
    Record<'span' | 'log' | 'traceMetric', {downsampled: number; standard: number}>
  >;
  // GDPR Info
  gdprDetails: GDPRDetails | null;
  hadCustomDynamicSampling: boolean;
  hasDismissedTrialEndingNotice: boolean;
  hasMigratedToBillingPlatform: boolean;
  id: string;

  // Added by SubscriptionStore to show/hide a UI element
  isEnterpriseTrial: boolean;
  isFree: boolean;

  // Subscription flags
  isManaged: boolean;
  isOverMemberLimit: boolean;

  isPartner: boolean;
  isPastDue: boolean;
  isSelfServePartner: boolean;
  isSponsored: boolean;
  isSuspended: boolean;

  lastTrialEnd: string | null;
  membersDeactivatedFromLimit: number;
  name: string;
  onDemandDisabled: boolean;
  onDemandInvoiced: boolean;
  onDemandMaxSpend: number;
  onDemandPeriodEnd: string;
  onDemandPeriodStart: string;
  onDemandSpendUsed: number;
  onTrialPlan: boolean;
  orgRetention: RetentionSettings | null;
  partner: Partner | null;
  paymentSource: {
    brand: string;
    countryCode: string | null;
    expMonth: number;
    expYear: number;
    last4: string;
    zipCode: string | null;
  } | null;
  pendingChanges: PendingChanges | null;
  // Subscription details
  plan: string;
  planDetails: Plan;
  /**
   * Total events allowed for the current usage period including gifted
   */
  renewalDate: string;
  slug: string;
  spendAllocationEnabled: boolean;
  sponsoredType: string | null;
  status: 'active' | 'trialing' | 'closed' | 'past_due';
  supportsOnDemand: boolean;
  suspensionReason: string | null;
  totalLicenses: number;
  totalMembers: number | null;
  totalProjects: number | null;
  trialEnd: string | null;
  trialPlan: string | null;
  type: BillingType;
  // Seats
  usedLicenses: number;
  acv?: number;
  addOns?: AddOns;
  // Billing information
  billingEmail?: string | null;
  channel?: string;
  /**
   * Optional without access, and possibly null with access
   */
  companyName?: string | null;
  countryCode?: string | null;

  // Refetch usage data if Subscription is updated
  isDeleted?: boolean;

  /** Admin-only marker; unavailable until the backend supports it. */
  isTest?: boolean;
  isTrialStarted?: boolean;
  /**
   * The contract's line items. Only for billing platform orgs.
   */
  lineItems?: SubscriptionLineItem[];
  msaUpdatedForDataConsent?: boolean;
  onDemandBudgets?: SubscriptionOnDemandBudgets;
  onDemandInvoicedManual?: boolean | null;
  orgStatus?: {id: string; name: string};

  owner?: {email: string; name: string};
  productTrials?: ProductTrial[];
  reservedBudgets?: ReservedBudget[];
  // Added by SubscriptionStore
  setAt?: number;
  /**
   * The contract's shared pools. Only for billing platform orgs.
   */
  sharedLineItems?: SharedLineItem[];
  stats?: {
    events24h: number;
    events30d: number;
    eventsPrev24h: number;
    eventsPrev30d: number;
  };
  stripeCustomerID?: string;
};

export type Feature = {description: string; name: string};

export type BillingConfig = {
  annualDiscount: number;
  defaultPlan: string;
  defaultReserved: Partial<Record<DataCategory, number>>;
  featureList: Record<string, Feature>;
  freePlan: string;
  id: string;
  planList: Plan[];
};

export type BillingStat = {
  accepted: number;
  date: string;
  dropped: {
    total: number;
    other?: number;
    overQuota?: number;
    spikeProtection?: number; // Calculated in UsageDetailItem
  };
  filtered: number;
  total: number;
  ts: string;
  // TODO(chart-cleanup): Used by v1 only
  isProjected?: boolean;
};
export type BillingStats = BillingStat[];

export type BillingStatTotal = {
  accepted: number;
  dropped: number;
  droppedOther: number;
  droppedOverQuota: number;
  droppedSpikeProtection: number;
  filtered: number;
  projected: number;
};

export type CustomerUsage = {
  periodEnd: string;
  periodStart: string;
  stats: Record<string, BillingStats>;
  totals: Record<string, BillingStatTotal>;
  eventTotals?: Record<string, Record<string, BillingStatTotal>>;
};

type StructuredAddress = {
  addressLine1: string | null;
  addressLine2: string | null;
  city: string | null;
  countryCode: string | null;
  postalCode: string | null;
  region: string | null;
};

type TaxNumberName = {taxId: string; taxIdName: string};

type SentryTaxIds = TaxNumberName & {region?: TaxNumberName & {code: string}};

export type Charge = {
  amount: number;
  amountRefunded: number;
  cardLast4: string | null;
  dateCreated: string;
  failureCode: string | null;
  id: string;
  isPaid: boolean;
  isRefunded: boolean;
  stripeID: string | null;
};

/**
 * What a receipt paid for.
 */
export type ReceiptType = 'subscription' | 'payg' | 'seer_token' | 'credit_grant';

export type InvoiceBase = StructuredAddress & {
  amount: number;
  amountBilled: number | null;
  amountRefunded: number;
  channel: string | null;
  chargeAttempts: number | null;
  creditApplied: number | null;
  dateCreated: string;
  displayAddress: string | null;
  id: string;
  isClosed: boolean;
  // guid
  isPaid: boolean;
  isRefunded: boolean;
  nextChargeAttempt: string | null;
  receipt: {url: string};
  sentryTaxIds: SentryTaxIds | null;
  taxNumber: string | null;
  type: string | null;
  /**
   * Only the receipts list returns this. Null when the API can't tell what the
   * receipt paid for.
   */
  receiptType?: ReceiptType | null;
  /**
   * Usage exports for the period (billing history or platform contract) the receipt bills usage for.
   */
  usageCsvLinks?: {csv: string; csvPerProject: string} | null;
};

export type Invoice = InvoiceBase & {
  charges: Charge[];
  customer:
    | Subscription
    | {
        id: string;
        isDeleted: boolean;
        // Null when the organization row is gone and nothing denormalized its slug.
        slug: string | null;
        name?: string;
      };
  defaultTaxName: string | null;
  effectiveAt: string | null;
  isReverseCharge: boolean;
  items: InvoiceItem[];
  periodEnd: string | null;
  periodStart: string | null;
  sender: {address: string[]; name: string};
};

type InvoiceItemData = {period?: any; plan?: any; quantity?: any};

type BaseInvoiceItem = {amount: number; description: string; type: InvoiceItemType};

export type InvoiceItem = BaseInvoiceItem & {
  data: InvoiceItemData;
  periodEnd: string;
  periodStart: string;
};

/**
 * Converts camelCase string to snake_case. Consecutive capitals are treated as
 * a single acronym (e.g. "profileDurationUI" -> "profile_duration_ui").
 * Examples: "monitorSeats" -> "monitor_seats", "errors" -> "errors"
 */
type CamelToSnake<
  S extends string,
  Prev extends 'lower' | 'upper' | '' = '',
> = S extends `${infer First}${infer Rest}`
  ? First extends Lowercase<First>
    ? `${First}${CamelToSnake<Rest, 'lower'>}`
    : First extends Uppercase<First>
      ? Rest extends ''
        ? `${Prev extends '' ? '' : Prev extends 'lower' ? '_' : ''}${Lowercase<First>}`
        : Rest extends `${infer Next}${infer _Tail}`
          ? Next extends Lowercase<Next>
            ? `${Prev extends '' ? '' : '_'}${Lowercase<First>}${CamelToSnake<
                Rest,
                'upper'
              >}`
            : `${Prev extends 'lower' ? '_' : ''}${Lowercase<First>}${CamelToSnake<
                Rest,
                'upper'
              >}`
          : never
      : `${First}${CamelToSnake<Rest, Prev>}`
  : S;

/**
 * Dynamically generate ondemand invoice item types from DATA_CATEGORY_INFO.
 * This automatically includes new billing categories without manual enum updates.
 *
 * Follows the pattern: `ondemand_${snake_case_plural}`
 * Example: DATA_CATEGORY_INFO.ERROR (plural: "errors") -> "ondemand_errors"
 * Example: DATA_CATEGORY_INFO.MONITOR_SEAT (plural: "monitorSeats") -> "ondemand_monitor_seats"
 */
type OnDemandInvoiceItemType = {
  [
    K in keyof typeof DATA_CATEGORY_INFO
  ]: (typeof DATA_CATEGORY_INFO)[K]['isBilledCategory'] extends true
    ? `ondemand_${CamelToSnake<(typeof DATA_CATEGORY_INFO)[K]['plural']>}`
    : never;
}[keyof typeof DATA_CATEGORY_INFO];

/**
 * Dynamically generate reserved invoice item types from DATA_CATEGORY_INFO.
 * This automatically includes new billing categories without manual enum updates.
 *
 * Follows the pattern: `reserved_${snake_case_plural}`
 * Example: DATA_CATEGORY_INFO.ERROR (plural: "errors") -> "reserved_errors"
 * Example: DATA_CATEGORY_INFO.MONITOR_SEAT (plural: "monitorSeats") -> "reserved_monitor_seats"
 */
type ReservedInvoiceItemType = {
  [
    K in keyof typeof DATA_CATEGORY_INFO
  ]: (typeof DATA_CATEGORY_INFO)[K]['isBilledCategory'] extends true
    ? `reserved_${CamelToSnake<(typeof DATA_CATEGORY_INFO)[K]['plural']>}`
    : never;
}[keyof typeof DATA_CATEGORY_INFO];

/**
 * Credit-related invoice item types (discounts, credits, refunds).
 * Exported as const array to enable runtime usage in filters.
 */
export const CREDIT_INVOICE_ITEM_TYPES = [
  'subscription_credit',
  'recurring_discount',
  'discount',
  'credit_applied', // Deprecated: replaced by balance_change
] as const;

type CreditInvoiceItemType = (typeof CREDIT_INVOICE_ITEM_TYPES)[number];

/**
 * Fee-related invoice item types (taxes, penalties).
 * Exported as const array to enable runtime usage in filters.
 */
export const FEE_INVOICE_ITEM_TYPES = ['sales_tax', 'cancellation_fee'] as const;

type FeeInvoiceItemType = (typeof FEE_INVOICE_ITEM_TYPES)[number];

/**
 * Seer/AI-related invoice item types (special billing for AI features).
 */
const _SEER_INVOICE_ITEM_TYPES = [
  'reserved_seer_budget', // Special case: shared budget for seer_autofix and seer_scanner
  'reserved_seer_users',
  'activated_seer_users',
] as const;

type SeerInvoiceItemType = (typeof _SEER_INVOICE_ITEM_TYPES)[number];

/**
 * Legacy/deprecated invoice item types (AM1 plans and old formats).
 */
const _LEGACY_INVOICE_ITEM_TYPES = [
  'ondemand', // Legacy: generic ondemand for AM1 plans
  'attachments', // Legacy: AM1 plans
  'transactions', // Legacy: AM1 plans
  'daily_events', // Deprecated
  'reserved', // Deprecated: legacy name for reserved_events
] as const;

type LegacyInvoiceItemType = (typeof _LEGACY_INVOICE_ITEM_TYPES)[number];

/**
 * Core subscription type.
 */
type SubscriptionInvoiceItemType = 'subscription';

/**
 * Balance change can be both credit (negative) or fee (positive).
 */
type BalanceChangeInvoiceItemType = 'balance_change';

/**
 * An adjustment that neither the plan nor the usage of a period produces.
 */
type OneTimeAdjustmentInvoiceItemType = 'one_time_adjustment';

/**
 * Unknown invoice item type (empty string).
 */
type UnknownInvoiceItemType = '';

/**
 * Static invoice item types that are not tied to data categories.
 * These must be manually maintained but change infrequently.
 */
type StaticInvoiceItemType =
  | UnknownInvoiceItemType
  | SubscriptionInvoiceItemType
  | BalanceChangeInvoiceItemType
  | OneTimeAdjustmentInvoiceItemType
  | CreditInvoiceItemType
  | FeeInvoiceItemType
  | SeerInvoiceItemType
  | LegacyInvoiceItemType;

/**
 * Complete invoice item type union.
 * Automatically stays in sync with backend when new billing categories are added.
 *
 * Migration from enum: Use string literals instead of enum members.
 * Before: InvoiceItemType.SUBSCRIPTION
 * After:  'subscription'
 */
export type InvoiceItemType =
  | OnDemandInvoiceItemType
  | ReservedInvoiceItemType
  | StaticInvoiceItemType;

export enum InvoiceStatus {
  PAID = 'paid',
  CLOSED = 'closed',
  AWAITING_PAYMENT = 'awaiting payment',
}

/**
 * Tags on the billing platform line item behind a category.
 */
export enum LineItemTag {
  /**
   * The line item bills Seer usage by LLM tokens (Seer credits).
   */
  GEN_AI_USAGE = 'gen_ai_usage',
}

export type BillingMetricHistory = {
  /**
   * Category name (e.g. "errors")
   */
  category: DataCategory;
  customPrice: number | null;
  free: number;
  onDemandBudget: number;
  onDemandQuantity: number;
  onDemandSpendUsed: number;
  /**
   * List order for billing metrics
   */
  order: number;
  paygCpe: number | null;
  prepaid: number;
  reserved: number | null;
  // TODO(isabella): Make SoftCapType an enum
  softCapType: 'ON_DEMAND' | 'TRUE_FORWARD' | null;
  usage: number;
  usageExceeded: boolean;
  isDisabled?: boolean;
  retention?: {downsampled: number | null; standard: number | null};
  /**
   * Tags on the billing platform line item. Empty on legacy plans.
   */
  tags?: string[];
};

export type BillingHistory = {
  categories: Record<string, BillingMetricHistory>;
  hadCustomDynamicSampling: boolean;
  id: string;
  isCurrent: boolean;
  links: {csv: string; csvPerProject: string};
  onDemandBudgetMode: OnDemandBudgetMode;
  onDemandMaxSpend: number;
  onDemandSpend: number;
  periodEnd: string;
  // is today between periodStart/periodEnd?
  periodStart: string;
  plan: string;
  planName: string;
  reserved: Partial<Record<DataCategory, number | null>>;
  usage: Partial<Record<DataCategory, number>>;
  planDetails?: Plan;
  reservedBudgets?: ReservedBudget[];
};

export type PreviewData = {
  atPeriodEnd: boolean;
  billedAmount: number;
  creditApplied: number;
  effectiveAt: string;
  invoiceItems: PreviewInvoiceItem[];
  previewToken: string;
  proratedAmount: number;
  /** Only set by the next-bill preview: the plan/period the bill covers is annual. */
  isAnnual?: boolean;
  paymentIntent?: string;
  paymentSecret?: string;
};

export type PreviewInvoiceItem = BaseInvoiceItem & {
  data: InvoiceItemData | null;
  period_end: string;
  period_start: string;
};

/**
 * Dynamically generate credit types from DATA_CATEGORY_INFO.
 * Uses SINGULAR form (unlike InvoiceItemType which uses plural).
 * This automatically includes new billing categories without manual enum updates.
 *
 * Follows the pattern: snake_case of singular
 * Example: DATA_CATEGORY_INFO.ERROR (singular: "error") -> "error"
 * Example: DATA_CATEGORY_INFO.LOG_BYTE (singular: "logByte") -> "log_byte"
 */
type DynamicCreditType = {
  [
    K in keyof typeof DATA_CATEGORY_INFO
  ]: (typeof DATA_CATEGORY_INFO)[K]['isBilledCategory'] extends true
    ? CamelToSnake<(typeof DATA_CATEGORY_INFO)[K]['singular']>
    : never;
}[keyof typeof DATA_CATEGORY_INFO];

/**
 * Static credit types not tied to data categories.
 * These must be manually maintained but change infrequently.
 */
type StaticCreditType =
  | 'discount' // Dollar-based recurring discount
  | 'percent' // Percentage-based recurring discount
  | 'seer_user'; // Special: maps to PREVENT_USER category (temporary until category renamed)

/**
 * Complete credit type union.
 * Automatically stays in sync with backend when new billing categories are added.
 *
 * Migration from enum: Use string literals instead of enum members.
 * Before: CreditType.ERROR
 * After:  'error'
 */
export type CreditType = DynamicCreditType | StaticCreditType;

type BaseRecurringCredit = {
  amount: number;
  id: number;
  periodEnd: string;
  periodStart: string;
};

interface RecurringDiscount extends BaseRecurringCredit {
  totalAmountRemaining: number;
  type: 'discount';
}

interface RecurringPercentDiscount extends BaseRecurringCredit {
  percentPoints: number;
  totalAmountRemaining: number;
  type: 'percent';
}

interface RecurringEventCredit extends BaseRecurringCredit {
  totalAmountRemaining: null;
  type:
    | 'error'
    | 'transaction'
    | 'span'
    | 'profile_duration'
    | 'profile_duration_ui'
    | 'attachment'
    | 'replay'
    | 'log_byte'
    | 'seer_user';
}

export type RecurringCredit =
  | RecurringDiscount
  | RecurringPercentDiscount
  | RecurringEventCredit;

// Response from /organizations/:orgSlug/payments/:invoiceId/new/
export type PaymentCreateResponse = {
  amount: string;
  clientSecret: string;
  currency: string;
  returnUrl: string;
  paymentIntentId?: string;
  requiresAction?: boolean;
};
// Response from /organizations/:orgSlug/payments/setup/
export type PaymentSetupCreateResponse = {
  clientSecret: string;
  id: string;
  lastError: string | null;
  status: string;
};

export enum FTCConsentLocation {
  CHECKOUT = 0,
  BILLING_DETAILS = 1,
}

export enum AddressType {
  STRUCTURED = 'structured',
  UNSTRUCTURED = 'unstructured',
}

export type BillingDetails = StructuredAddress & {
  addressType: AddressType | null;
  billingEmail: string | null;
  companyName: string | null;
  displayAddress: string | null;
  taxNumber: string | null;
};

export interface MonitorCountResponse {
  disabledMonitorCount: number;
  enabledMonitorCount: number;
  overQuotaMonitorCount: number;
}

export type PendingReservedBudget = {
  categories: Partial<Record<DataCategory, boolean | null>>;
  reservedBudget: number;
};

export type ReservedBudget = {
  /**
   * The categories included in the budget and their respective ReservedBudgetMetricHistory
   */
  categories: Partial<Record<DataCategory, ReservedBudgetMetricHistory>>;
  /**
   * The amount of free budget gifted in the associated usage cycle
   */
  freeBudget: number;
  /**
   * The id of the ReservedBudgetHistory object
   */
  id: string;
  /**
   * The percentage of the budget used, including gifted budget
   */
  percentUsed: number;
  /**
   * The amount of budget in the associated usage cycle, excluding gifted budget
   */
  reservedBudget: number;
  /**
   * The amount of budget used in the associated usage cycle
   */
  totalReservedSpend: number;
} & ReservedBudgetCategory;

export type ReservedBudgetMetricHistory = {
  reservedCpe: number; // in cents
  reservedSpend: number;
};

type PolicyConsent = {
  acceptedVersion: string;
  createdAt: string;
  userEmail: string;
  userName: string;
};

export type Policy = {
  active: boolean;
  /** Policy consent signature data if policy has been signed. Null if not signed or hasSignature is false. */
  consent: PolicyConsent | null;
  /** True if the policy can be signed. */
  hasSignature: boolean;
  /** Readable policy name */
  name: string;
  /** Slug of a parent policy that needs consent before this policy */
  parent: string | null;
  slug: string;
  /** True if no parent policies */
  standalone: boolean;
  /** The date of the current version */
  updatedAt: string | null;
  url: string | null;
  /** The current version */
  version: string | null;
};

type PolicyFile = {checksum: string; name: string; size: number};

export type PolicyRevision = {
  createdAt: string;
  current: boolean;
  file: PolicyFile | null;
  url: string | null;
  version: string;
};

export interface BilledDataCategoryInfo extends DataCategoryInfo {
  /**
   * Whether the category is supported for spend allocations
   */
  canAllocate: boolean;
  /**
   * Whether the category is supported for product trials
   */
  canProductTrial: boolean;
  /**
   * The tooltip text for the checkout page
   */
  checkoutTooltip: string | null;
  /**
   * The feature flag that enables the category
   */
  feature: string | null;
  /**
   * The event multiplier for gifts
   */
  freeEventsMultiple: number;
  /**
   * Has per-category PAYG
   */
  hasPerCategory: boolean;
  /**
   * Whether the category has spike protection support
   */
  hasSpikeProtection: boolean;
  /**
   * How usage is tallied for the category
   */
  tallyType: 'usage' | 'seat';
  /**
   * Feature flag required for admin-only product trials.
   * - `string`: Feature flag name - trials only available if org has this flag
   * - `true`: Graduated - trials always available (no flag check needed)
   * - `null/undefined`: Not an admin-only trial category
   */
  adminOnlyProductTrialFeature?: string | boolean | null;
  /**
   * The shortened form of the singular unit name (ie. 'error', 'hour', 'monitor').
   */
  shortenedUnitName?: string;
}

type SeatStatus =
  | 'UNKNOWN'
  | 'ASSIGNED'
  | 'OVER_QUOTA'
  | 'DISABLED_FOR_BILLING'
  | 'REMOVED'
  | 'REALLOCATED';

export type BillingSeatAssignment = {
  billingMetric: DataCategory;
  created: string;
  displayName: string;
  id: number;
  isTrialSeat: boolean;
  projectId: number;
  seatIdentifier: string;
  status: SeatStatus;
};

/**
 * A manual ingestion pause, as returned by `/_admin/customers/{org}/pauses/`.
 */
export type ManualPause = {
  category: string | null;
  dateCreated: string;
  id: string;
  project: Pick<Project, 'id' | 'slug'> | null;
  reason: string;
};
