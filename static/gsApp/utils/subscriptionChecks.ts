import {DataCategory} from 'sentry/types/core';
import {defined} from 'sentry/utils/defined';

import {PlanName} from 'getsentry/types';
import type {Plan, Subscription} from 'getsentry/types';

// Plan and trial checks that run on every page. They live apart from
// `getsentry/utils/billing` so the app shell does not have to load the
// formatting and pricing helpers in there.

export const hasPerformance = (plan?: Plan) => {
  return (
    // Older plans will have Transactions
    plan?.categories?.includes(DataCategory.TRANSACTIONS) ||
    // AM3 Onwards will have Spans
    plan?.categories?.includes(DataCategory.SPANS)
  );
};

export const isDeveloperPlan = (plan?: Plan) => plan?.name === PlanName.DEVELOPER;

export const isBizPlanFamily = (plan?: Plan) => plan?.name.includes(PlanName.BUSINESS);

export const isTeamPlanFamily = (plan?: Plan) => plan?.name.includes(PlanName.TEAM);

export const displayPlanName = (plan?: Plan | null) => {
  return plan?.isEnterprise ? 'Enterprise' : (plan?.name ?? '[unavailable]');
};

/**
 * Whether the subscription is currently on a trial, derived from `trialPlan`
 * (non-null iff trialing).
 */
export const isTrial = (subscription: Subscription) => defined(subscription.trialPlan);

export const isBusinessTrial = (subscription: Subscription) => {
  return isTrial(subscription) && !subscription.isEnterpriseTrial;
};
