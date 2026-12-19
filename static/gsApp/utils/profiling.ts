import {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';

import {OnDemandBudgetMode, type Subscription} from 'getsentry/types';
import {isContinuousProfiling} from 'getsentry/utils/dataCategory';

export enum BudgetUsage {
  EXCEEDED = 'exceeded',
  AVAILABLE = 'available',
  UNAVAILABLE = 'unavailable',
  UNKNOWN = 'unknown',
}

export function checkBudgetUsageFor(
  subscription: Subscription,
  dataCategory: DataCategory.PROFILE_DURATION | DataCategory.PROFILE_DURATION_UI
): BudgetUsage {
  const category = subscription.categories[dataCategory];
  if (!category) {
    return BudgetUsage.UNKNOWN;
  }

  if (
    (category.reserved && category.reserved > 0) ||
    (category.free && category.free > 0) ||
    (category.onDemandBudget && category.onDemandBudget > 0) ||
    (category.onDemandQuantity && category.onDemandQuantity > 0)
  ) {
    if (category.usageExceeded) {
      return BudgetUsage.EXCEEDED;
    }
    return BudgetUsage.AVAILABLE;
  }

  if (subscription.onDemandMaxSpend) {
    if (category.usageExceeded) {
      return BudgetUsage.EXCEEDED;
    }
    return BudgetUsage.AVAILABLE;
  }

  return BudgetUsage.UNAVAILABLE;
}

/**
 * Whether the category is profiling hours that the organization can't buy with its
 * shared pay-as-you-go budget. Sentry blocks this profiling past included and gifted
 * hours, so a bigger budget doesn't help and the organization has to contact support.
 */
export function isProfilingPaygIneligible(
  organization: Organization,
  subscription: Subscription,
  category: DataCategory
): boolean {
  return (
    isContinuousProfiling(category) &&
    organization.features.includes('profiling-payg-ineligible') &&
    subscription.onDemandBudgets?.budgetMode === OnDemandBudgetMode.SHARED
  );
}
