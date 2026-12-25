import {useEffect, useState} from 'react';

import {DataCategory} from 'sentry/types/core';
import type {TracingByDefaultEligibility} from 'sentry/types/overrides';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import type {Subscription} from 'getsentry/types';

const TRACING_CATEGORIES = [
  DataCategory.SPANS,
  DataCategory.SPANS_INDEXED,
  DataCategory.TRANSACTIONS,
];

/**
 * Whether new projects can have Tracing selected by default: only orgs where extra
 * spans can't cost money. A failed subscription request ends the wait and leaves the
 * org out, so the default can't change after the user has seen it.
 */
export function useTracingByDefaultEligibility(): TracingByDefaultEligibility {
  const {slug} = useOrganization();
  const subscription = useSubscription();
  const [failedOrgSlug, setFailedOrgSlug] = useState<string | null>(null);
  const hasFailed = failedOrgSlug === slug;
  const isPending = !subscription && !hasFailed;

  useEffect(() => {
    if (!isPending) {
      return;
    }
    // loadData resolves even when the request fails, and records the error instead.
    SubscriptionStore.loadData(slug).then(() => {
      if (SubscriptionStore.errors[slug] !== undefined) {
        setFailedOrgSlug(slug);
      }
    });
  }, [isPending, slug]);

  return {
    isEligible: !!subscription && !hasFailed && !canBeChargedForSpans(subscription),
    isPending,
  };
}

function canBeChargedForSpans(subscription: Subscription): boolean {
  // No budget is 0 on legacy subscriptions and null on the billing platform.
  if (subscription.onDemandMaxSpend) {
    return true;
  }
  // Soft-capped contracts are billed for overages without a pay-as-you-go budget.
  return TRACING_CATEGORIES.some(
    category => !!subscription.categories[category]?.softCapType
  );
}
