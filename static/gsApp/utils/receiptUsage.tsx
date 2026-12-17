import moment from 'moment-timezone';

import type {DataCategory} from 'sentry/types/core';

import type {
  BillingHistory,
  BillingMetricHistory,
  InvoiceBase,
  ReservedBudget,
} from 'getsentry/types';
import {OnDemandBudgetMode} from 'getsentry/types';

/**
 * A category of a receipt's usage table: the accepted usage of its usage CSV,
 * in base units, and the reserved and gifted volumes, in reserved units, and
 * the pay-as-you-go spend of the period the receipt billed.
 */
type ReceiptUsageCategory = {
  /** A data category, such as `errors`, or a line item uid. */
  category: string;
  gifted: number;
  label: string;
  /** Pay-as-you-go spend, in cents. */
  onDemandSpend: number;
  /** Null when the period's package is gone, so its reservation is unknown. */
  reserved: number | null;
  usage: number;
  /** The category's own pay-as-you-go budget, in cents; 0 with a shared budget. */
  onDemandBudget?: number;
  /** Reserved plus gifted, in reserved units; null when the reservation is unknown. */
  prepaid?: number | null;
  softCapType?: BillingMetricHistory['softCapType'];
};

/**
 * The usage table of a receipt (`/customers/$organizationIdOrSlug/invoices/$invoiceId/usage/`).
 */
export type ReceiptUsage = {
  categories: ReceiptUsageCategory[];
  onDemandMaxSpend: number;
  onDemandSpend: number;
  periodEnd: string;
  periodStart: string;
  planName: string | null;
  onDemandBudgetMode?: OnDemandBudgetMode;
  /** Only for users with budget access. */
  reservedBudgets?: ReservedBudget[];
};

/**
 * A receipt of `/customers/$organizationIdOrSlug/invoices/?usage=1`: one that
 * bills usage, with its usage table.
 */
export type ReceiptWithUsage = InvoiceBase & {usage: ReceiptUsage};

/**
 * The period a receipt billed, in the shape of a `/history/` row, so the Usage
 * panel shows a migrated org's periods as it shows a legacy org's.
 */
export function receiptAsHistory({
  id,
  dateCreated,
  usageCsvLinks,
  usage,
}: ReceiptWithUsage): BillingHistory {
  const categories: Record<string, BillingMetricHistory> = {};
  usage.categories.forEach((category, order) => {
    const {reserved, gifted} = category;
    categories[category.category] = {
      category: category.category as DataCategory,
      customPrice: null,
      free: gifted,
      onDemandBudget: category.onDemandBudget ?? 0,
      onDemandQuantity: 0,
      onDemandSpendUsed: category.onDemandSpend,
      order,
      paygCpe: null,
      prepaid:
        category.prepaid ??
        // Unlimited and budget sentinels are negative, and pass through.
        (reserved === null ? 0 : reserved < 0 ? reserved : reserved + gifted),
      reserved,
      reservedUnknown: reserved === null,
      softCapType: category.softCapType ?? null,
      usage: category.usage,
      usageExceeded: false,
    };
  });
  return {
    categories,
    hadCustomDynamicSampling: false,
    id,
    isCurrent: false,
    links: usageCsvLinks ?? {csv: '', csvPerProject: ''},
    onDemandBudgetMode: usage.onDemandBudgetMode ?? OnDemandBudgetMode.SHARED,
    onDemandMaxSpend: usage.onDemandMaxSpend,
    onDemandSpend: usage.onDemandSpend,
    periodEnd: usage.periodEnd,
    periodStart: usage.periodStart,
    plan: `Receipt of ${moment(dateCreated).format('ll')}`,
    planName: usage.planName ?? '',
    reserved: {},
    usage: {},
    reservedBudgets: usage.reservedBudgets,
  };
}
