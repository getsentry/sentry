import {useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';

import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {BillingConfigTier} from 'getsentry/constants';
import type {
  BillingConfig,
  BillingMetricHistory,
  EventBucket,
  Plan,
  Subscription,
} from 'getsentry/types';
import {hasPerformance} from 'getsentry/utils/billing';
import {getBucket} from 'getsentry/views/amCheckout/utils';

import type {Reservations} from './types';

type Opts = {organization: Organization; subscription: Subscription; enabled?: boolean};

type State = {plan: undefined | Plan; reservations: undefined | Reservations};

const DEFAULT_STATE: State = {plan: undefined, reservations: undefined};

function canComparePrices(subscription: Subscription, initialPlan: Plan) {
  return (
    // MMx event buckets are priced differently
    hasPerformance(subscription?.planDetails) &&
    subscription.planDetails.name === initialPlan.name &&
    subscription.planDetails.billingInterval === initialPlan.billingInterval
  );
}

export function useUpgradeNowParams({organization, subscription, enabled = true}: Opts) {
  const {isPending, data: billingConfig} = useQuery({
    ...apiOptions.as<BillingConfig>()(
      '/customers/$organizationIdOrSlug/billing-config/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {tier: BillingConfigTier.UPSELL},
        staleTime: 0,
      }
    ),
    enabled,
  });

  const result = useMemo(() => {
    if (isPending || !billingConfig || !enabled) {
      return DEFAULT_STATE;
    }

    const am2Plan = billingConfig.planList.find(
      plan =>
        plan.basePrice &&
        plan.userSelectable &&
        plan.billingInterval === subscription.billingInterval &&
        plan.name === subscription.planDetails?.name
    );

    if (!am2Plan) {
      return DEFAULT_STATE;
    }

    const initialPlan = subscription.planDetails;
    const canCompare = canComparePrices(subscription, initialPlan);

    const histories: Partial<Record<string, BillingMetricHistory>> =
      subscription.categories;
    const am2Buckets: Partial<Record<string, EventBucket[]>> = am2Plan.planCategories;

    const reserved = Object.fromEntries(
      Object.entries(subscription.planDetails.planCategories)
        .filter(([category]) => histories[category])
        .map(([category, eventBuckets]) => {
          const currentHistory = histories[category];
          let events = currentHistory?.reserved ?? 0;

          if (canCompare) {
            const price = getBucket({events, buckets: eventBuckets}).price;
            const eventsByPrice = getBucket({
              price,
              buckets: am2Buckets[category],
            }).events;
            events = Math.max(events, eventsByPrice);
          }
          return [category, events];
        })
    );

    return {
      plan: am2Plan,
      reservations: {
        reservedErrors: reserved.errors,
        reservedTransactions: reserved.transactions,
        reservedReplays: reserved.replays,
        reservedAttachments: reserved.attachments,
        reservedMonitorSeats: reserved.monitorSeats,
        reservedUptime: reserved.uptime,
        reservedProfileDuration: reserved.profileDuration,
        reservedProfileDurationUI: reserved.profileDurationUI,
        reservedLogBytes: reserved.logBytes,
        reservedSpans: reserved.spans,
        reservedSeerAutofix: reserved.seerAutofix,
        reservedSeerScanner: reserved.seerScanner,
        reservedSeerUsers: reserved.seerUsers,
        reservedSizeAnalyses: reserved.sizeAnalyses,
        reservedTraceMetricBytes: reserved.traceMetricBytes,
      },
    };
  }, [billingConfig, isPending, subscription, enabled]);

  return result;
}
