import {useEffect, useState} from 'react';

import type {TracingByDefaultEligibility} from 'sentry/types/overrides';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

/**
 * Whether new projects can have Tracing selected by default: only orgs with no
 * pay-as-you-go budget. Contracts with a soft cap are included on purpose, although
 * they can be billed for overages. A failed subscription request ends the wait and
 * leaves the org out, so the default can't change after the user has seen it.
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
    // No budget is 0 on legacy subscriptions and null on the billing platform.
    isEligible: !!subscription && !hasFailed && !subscription.onDemandMaxSpend,
    isPending,
  };
}
