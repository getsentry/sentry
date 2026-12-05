import {useEffect, useMemo, useState} from 'react';
import moment from 'moment-timezone';

import {MAX_PICKABLE_DAYS} from 'sentry/constants';
import {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {
  ErrorsUpsellFooter,
  getBestMaxPickableDays,
  getMaxPickableDays,
  SpansUpsellFooter,
  type MaxPickableDaysOptions,
  type UseMaxPickableDaysProps,
} from 'sentry/utils/useMaxPickableDays';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import type {Subscription} from 'getsentry/types';

export function useDefaultMaxPickableDays() {
  const subscription = useSubscription();
  return subscription?.planDetails?.retentionDays ?? MAX_PICKABLE_DAYS;
}

export function useMaxPickableDays({
  dataCategories,
}: UseMaxPickableDaysProps): MaxPickableDaysOptions {
  const organization = useOrganization();
  const subscription = useSubscription();
  const [failedOrgSlug, setFailedOrgSlug] = useState<string | null>(null);
  const isLoading = !subscription && failedOrgSlug !== organization.slug;

  // Callers wait on isLoading, so a failed subscription request must stop the wait
  // instead of leaving them loading forever. Retries a load that failed earlier.
  useEffect(() => {
    if (!isLoading) {
      return;
    }
    // loadData resolves even when the request fails, and records the error instead.
    SubscriptionStore.loadData(organization.slug).then(() => {
      if (SubscriptionStore.errors[organization.slug] !== undefined) {
        setFailedOrgSlug(organization.slug);
      }
    });
  }, [isLoading, organization.slug]);

  return useMemo(() => {
    function getMaxPickableDaysFor(dataCategory: DataCategory) {
      const maxPickableDays = getMaxPickableDaysBySubscription(
        dataCategory,
        subscription,
        organization
      );
      if (defined(maxPickableDays)) {
        return maxPickableDays;
      }
      return getMaxPickableDays(dataCategory, organization);
    }

    return {...getBestMaxPickableDays(dataCategories, getMaxPickableDaysFor), isLoading};
  }, [dataCategories, isLoading, organization, subscription]);
}

function getMaxPickableDaysBySubscription(
  dataCategory: DataCategory,
  subscription: Subscription | null,
  organization: Organization
): MaxPickableDaysOptions | undefined {
  switch (dataCategory) {
    case DataCategory.SPANS:
    case DataCategory.SPANS_INDEXED: {
      // first day we started 13 months downsampled retention
      const firstAvailableDate = moment('2025-09-01');
      const now = moment();
      const elapsedDays = Math.max(0, Math.round(now.diff(firstAvailableDate, 'days')));

      const maxPickableDays = Math.min(
        elapsedDays, // only allow back up to the first available day
        Math.max(
          ...[
            30, // default 30 days retention
            subscription?.effectiveRetentions?.span?.standard,
            subscription?.effectiveRetentions?.span?.downsampled,
          ].filter<number>(defined)
        )
      );

      return {
        maxPickableDays,
        maxUpgradableDays: Math.max(
          90, // use 90 days as a placeholder, business plans get 13 months downsampled retention
          Math.min(maxPickableDays, elapsedDays)
        ),
        upsellFooter: SpansUpsellFooter,
      };
    }
    case DataCategory.TRACE_METRICS: {
      // EAP stores full-fidelity data for 30 days (EAP_FULL_FIDELITY_RETENTION_DAYS).
      // Queries beyond that window return downsampled data with reduced fidelity.
      // Only flagged orgs get a range longer than 30 days.
      const maxPickableDays = organization.features.includes('tracemetrics-90-day-range')
        ? Math.max(
            ...[
              90,
              subscription?.effectiveRetentions?.traceMetric?.standard,
              subscription?.effectiveRetentions?.traceMetric?.downsampled,
            ].filter<number>(defined)
          )
        : 30;
      return {maxPickableDays, maxUpgradableDays: maxPickableDays, defaultPeriod: '24h'};
    }
    case DataCategory.LOG_BYTE:
    case DataCategory.LOG_ITEM: {
      const maxPickableDays = Math.max(
        ...[
          30, // default 30 day retention
          subscription?.effectiveRetentions?.log?.standard,
          subscription?.effectiveRetentions?.log?.downsampled,
        ].filter<number>(defined)
      );
      return {
        maxPickableDays,
        maxUpgradableDays: Math.max(
          30, // use 30 as a placeholder, all plans get 30 days retention
          maxPickableDays
        ),
        defaultPeriod: '24h',
      };
    }
    case DataCategory.PROFILE_CHUNKS:
    case DataCategory.PROFILE_CHUNKS_UI:
    case DataCategory.PROFILE_DURATION:
    case DataCategory.PROFILE_DURATION_UI:
      return {maxPickableDays: 30, maxUpgradableDays: 30, defaultPeriod: '24h'};
    case DataCategory.TRANSACTIONS:
    case DataCategory.REPLAYS:
      return {
        maxPickableDays: subscription?.planDetails?.retentionDays ?? MAX_PICKABLE_DAYS,
        maxUpgradableDays: MAX_PICKABLE_DAYS,
      };
    case DataCategory.ERRORS:
      return {
        // we're trying to emulate the spans behavior which uses 30 as a default
        maxPickableDays: subscription?.planDetails?.retentionDays ?? 30,
        maxUpgradableDays: MAX_PICKABLE_DAYS,
        upsellFooter: ErrorsUpsellFooter,
      };
    default:
      return undefined;
  }
}
