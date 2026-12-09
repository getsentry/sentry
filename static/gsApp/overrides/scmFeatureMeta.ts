import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {
  FALLBACK_FEATURE_META,
  type FeatureMeta,
} from 'sentry/components/onboarding/scm/useScmFeatureMeta';
import {t} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';

import type {BillingConfig, Plan} from 'getsentry/types';
import {formatReservedWithUnits} from 'getsentry/utils/billing';

type DynamicCategoryFormat = {
  category: DataCategory;
  formatQuantity: (events: number) => string;
  formatTooltip: (quantity: string) => string;
  formatVolume: (quantity: string) => string;
};

// Categories whose free-plan volume is sourced from billing-config. PROFILING is
// intentionally absent — its free-plan duration is 0 and the fallback "Usage-based"
// copy is what we want to keep showing.
const DYNAMIC_FORMATS: Partial<Record<ProductSolution, DynamicCategoryFormat>> = {
  [ProductSolution.ERROR_MONITORING]: {
    category: DataCategory.ERRORS,
    formatQuantity: events => formatReservedWithUnits(events, DataCategory.ERRORS),
    formatVolume: quantity => t('%s errors / mo', quantity),
    formatTooltip: quantity =>
      t(
        'Your Free plan includes %s errors / month. Upgrade to Team or Business to send more.',
        quantity
      ),
  },
  [ProductSolution.PERFORMANCE_MONITORING]: {
    category: DataCategory.SPANS,
    formatQuantity: events =>
      formatReservedWithUnits(events, DataCategory.SPANS, {isAbbreviated: true}),
    formatVolume: quantity => t('%s spans / mo', quantity),
    formatTooltip: quantity =>
      t(
        'Your Free plan includes %s spans / month. Upgrade to Team or Business to send more.',
        quantity
      ),
  },
  [ProductSolution.SESSION_REPLAY]: {
    category: DataCategory.REPLAYS,
    formatQuantity: events => formatReservedWithUnits(events, DataCategory.REPLAYS),
    formatVolume: quantity => t('%s replays / mo', quantity),
    formatTooltip: quantity =>
      t(
        'Your Free plan includes %s replays / month. Upgrade to Team or Business to send more.',
        quantity
      ),
  },
  [ProductSolution.LOGS]: {
    category: DataCategory.LOG_BYTE,
    formatQuantity: gigabytes =>
      formatReservedWithUnits(gigabytes, DataCategory.LOG_BYTE),
    formatVolume: quantity => t('%s logs / mo', quantity),
    formatTooltip: quantity =>
      t(
        'Your Free plan includes %s logs / month. Upgrade to Team or Business to send more.',
        quantity
      ),
  },
  [ProductSolution.METRICS]: {
    category: DataCategory.TRACE_METRIC_BYTE,
    formatQuantity: gigabytes =>
      formatReservedWithUnits(gigabytes, DataCategory.TRACE_METRIC_BYTE),
    formatVolume: quantity => t('%s / mo', quantity),
    formatTooltip: quantity =>
      t(
        'Your Free plan includes %s metrics / month. Upgrade to Team or Business to send more.',
        quantity
      ),
  },
};

function findFreePlan(planList: Plan[], freePlanId: string): Plan | undefined {
  return planList.find(plan => plan.id === freePlanId);
}

function getFreeVolume(plan: Plan, category: DataCategory): number | undefined {
  const buckets = plan.planCategories[category];
  return buckets?.[0]?.events;
}

/**
 * Builds the SCM onboarding feature cards from the free plan's volumes, or
 * returns null when the billing config has no free plan.
 */
export function buildScmFeatureMeta(
  billingConfig: BillingConfig
): Record<ProductSolution, FeatureMeta> | null {
  const freePlan = findFreePlan(billingConfig.planList, billingConfig.freePlan);
  if (!freePlan) {
    return null;
  }

  const meta: Record<ProductSolution, FeatureMeta> = {...FALLBACK_FEATURE_META};
  for (const [productKey, format] of Object.entries(DYNAMIC_FORMATS)) {
    if (!format) {
      continue;
    }
    const product = productKey as ProductSolution;
    const events = getFreeVolume(freePlan, format.category);
    if (events === undefined || events <= 0) {
      continue;
    }
    const quantity = format.formatQuantity(events);
    meta[product] = {
      ...FALLBACK_FEATURE_META[product],
      volume: format.formatVolume(quantity),
      volumeTooltip: format.formatTooltip(quantity),
    };
  }

  return meta;
}
