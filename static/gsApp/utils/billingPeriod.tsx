import moment from 'moment-timezone';

import type {DataCategory} from 'sentry/types/core';

import type {BillingHistory, BillingMetricHistory, ReservedBudget} from 'getsentry/types';
import {OnDemandBudgetMode} from 'getsentry/types';

/**
 * A category of a migrated org's billing period, from its receipt's usage CSV.
 * Usage is in base units; reserved and gifted volumes are in reserved units,
 * as on a legacy period.
 */
type BillingPeriodCategory = {
  /** A data category, such as `errors`, or a line item uid. */
  category: string;
  gifted: number;
  label: string;
  /** Pay-as-you-go spend, in cents. */
  onDemandSpend: number;
  /** Null when the period's package is gone, so its reservation is unknown. */
  reserved: number | null;
  usage: number;
};

/**
 * A row of `/customers/$organizationIdOrSlug/billing-periods/`: a migrated
 * org's open contract, or the period that one of its receipts billed.
 */
export type BillingPeriod = {
  categories: BillingPeriodCategory[];
  id: string;
  isCurrent: boolean;
  links: {csv: string; csvPerProject: string};
  onDemandMaxSpend: number | null;
  onDemandSpend: number;
  periodEnd: string;
  periodStart: string;
  planName: string | null;
  /** The receipt that billed the period; null for the open contract. */
  receipt: {dateCreated: string; id: string} | null;
  reservedBudgets?: ReservedBudget[];
};

/**
 * A billing period in the shape of a `/history/` row, so the pages that list
 * periods show a migrated org's as they show a legacy org's. `plan` says what
 * billed the period: its receipt, or nothing yet.
 */
export function billingPeriodAsHistory(period: BillingPeriod): BillingHistory {
  const categories: Record<string, BillingMetricHistory> = {};
  period.categories.forEach((category, order) => {
    const {reserved, gifted} = category;
    categories[category.category] = {
      category: category.category as DataCategory,
      customPrice: null,
      free: gifted,
      onDemandBudget: 0,
      onDemandQuantity: 0,
      onDemandSpendUsed: category.onDemandSpend,
      order,
      paygCpe: null,
      // Unlimited and budget sentinels are negative, and pass through.
      prepaid: reserved === null ? 0 : reserved < 0 ? reserved : reserved + gifted,
      reserved,
      reservedUnknown: reserved === null,
      softCapType: null,
      usage: category.usage,
      usageExceeded: false,
    };
  });
  return {
    categories,
    hadCustomDynamicSampling: false,
    id: period.id,
    isCurrent: period.isCurrent,
    links: period.links,
    onDemandBudgetMode: OnDemandBudgetMode.SHARED,
    onDemandMaxSpend: period.onDemandMaxSpend ?? 0,
    onDemandSpend: period.onDemandSpend,
    periodEnd: period.periodEnd,
    periodStart: period.periodStart,
    plan: period.receipt
      ? `Receipt of ${moment(period.receipt.dateCreated).format('ll')}`
      : period.isCurrent
        ? ''
        : 'Not billed',
    planName: period.planName ?? '',
    reserved: {},
    usage: {},
    reservedBudgets: period.reservedBudgets,
  };
}
