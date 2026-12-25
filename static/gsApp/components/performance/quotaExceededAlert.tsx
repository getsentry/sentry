import {useEffect} from 'react';
import moment from 'moment-timezone';

import {Alert} from '@sentry/scraps/alert';
import {formatDateTime, type DateTimeOptions} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {tct} from 'sentry/locale';
import {DataCategory, type PageFilterDatetime} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {parsePeriodToHours} from 'sentry/utils/duration/parsePeriodToHours';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {usePerformanceUsageStats} from 'getsentry/overrides/performance/usePerformanceUsageStats';
import type {Subscription} from 'getsentry/types';
import {hasPaygBudgetForCategory, supportsPayg} from 'getsentry/utils/billing';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

// Returns the beggining of statsPeriod formatted like "Jan 1, 2022"
// or absolute date range formatted like "Jan 1, 2022 - Jan 2, 2022"
function getFormattedDateTime(dateTime: PageFilterDatetime): string | null {
  const {start, end, period} = dateTime;
  const format = {
    mode: 'date',
    year: 'always',
    showTimezone: false,
    timezone: 'UTC',
  } satisfies DateTimeOptions;

  if (period) {
    const periodToHours = parsePeriodToHours(period);
    const periodStartDate = new Date(Date.now() - periodToHours * 60 * 60 * 1000);
    return formatDateTime(periodStartDate, format);
  }

  if (start && end) {
    return `${formatDateTime(new Date(start), format)} - ${formatDateTime(new Date(end), format)}`;
  }

  return null;
}

function getDatasetCategory(
  subscription: Subscription,
  traceItemDataset: TraceItemDatasetGS
): DataCategory {
  if (traceItemDataset === 'logs') {
    return DataCategory.LOG_BYTE;
  }
  return DataCategory.TRANSACTIONS in subscription.categories
    ? DataCategory.TRANSACTIONS
    : DataCategory.SPANS;
}

/**
 * Self-serve plans include a volume of some categories, such as logs, but sell no reserve.
 */
function hasReservedVolume(subscription: Subscription, category: DataCategory) {
  const buckets = subscription.planDetails.planCategories[category] ?? [];
  // A managed contract sets its own reserve, and its plan data does not show whether it did.
  return !subscription.canSelfServe || buckets.length > 1;
}

/**
 * Some categories, such as logs, are sold with one included volume and no larger tier.
 */
function canIncreaseReservedVolume(subscription: Subscription, category: DataCategory) {
  // An account manager can sell a volume that checkout does not offer.
  if (!subscription.canSelfServe) {
    return true;
  }
  const reserved = subscription.categories[category]?.reserved ?? 0;
  const buckets = subscription.planDetails.planCategories[category] ?? [];
  return buckets.some(bucket => bucket.events > reserved);
}

function useQuotaExceededAlertMessage(
  subscription: Subscription,
  organization: Organization,
  traceItemDataset: TraceItemDatasetGS,
  referrer: string
) {
  const {selection} = usePageFilters();

  const category = getDatasetCategory(subscription, traceItemDataset);
  const hasExceededExploreItemUsageLimit =
    subscription.categories[category]?.usageExceeded ?? false;

  const {data: performanceUsageStats} = usePerformanceUsageStats({
    organization,
    dateRange: selection.datetime,
    projectIds: selection.projects,
    traceItemDataset,
  });

  // Check if data was dropped due to exceeding the quota of the dataset
  const droppedEventsCount = performanceUsageStats?.totals['sum(quantity)'] || 0;

  if (droppedEventsCount === 0 || !hasExceededExploreItemUsageLimit) {
    return null;
  }

  const formattedDateRange = getFormattedDateTime(selection.datetime);
  const billingPageLink = (
    <Link
      to={{
        pathname: '/checkout/',
        search: qs.stringifySearch({referrer, skipBundles: true}),
      }}
    />
  );

  const periodRenewalDate = moment(subscription.onDemandPeriodEnd)
    .add(1, 'days')
    .format('ll');

  const budgetType = subscription.planDetails.budgetTerm;
  // A plan can sell pay-as-you-go for some categories only.
  const hasPaygRate = subscription.planDetails.onDemandCategories.includes(category);
  const hasBudget = hasPaygRate && hasPaygBudgetForCategory(subscription, category);

  let action: React.ReactNode;
  if (hasBudget) {
    action = tct('[billingPageLink:increase your [budgetType] budget]', {
      billingPageLink,
      budgetType,
    });
  } else if (canIncreaseReservedVolume(subscription, category)) {
    action = tct('[billingPageLink:increase your reserved volumes]', {billingPageLink});
  } else if (hasPaygRate && supportsPayg(subscription)) {
    action = tct('[billingPageLink:set a [budgetType] budget]', {
      billingPageLink,
      budgetType,
    });
  } else {
    action = tct('[billingPageLink:upgrade your plan]', {billingPageLink});
  }

  let suggestion: React.ReactNode;
  if (!formattedDateRange) {
    suggestion = tct('If you need more, [action].', {action});
  } else if (selection.datetime.period) {
    suggestion = tct(
      'If you need more, [action] or adjust your date range prior to [formattedDateRange].',
      {action, formattedDateRange}
    );
  } else {
    suggestion = tct(
      'If you need more, [action] or adjust your date range before or after [formattedDateRange].',
      {action, formattedDateRange}
    );
  }

  if (hasBudget) {
    return tct(
      'You’ve exceeded your [budgetType] budget during this date range and results will be skewed. We can’t collect more [datasetType] until [periodRenewalDate]. [suggestion]',
      {budgetType, periodRenewalDate, datasetType: traceItemDataset, suggestion}
    );
  }
  if (hasReservedVolume(subscription, category)) {
    return tct(
      'You’ve exceeded your reserved volumes during this date range and results will be skewed. We can’t collect more [datasetType] until [periodRenewalDate]. [suggestion]',
      {periodRenewalDate, datasetType: traceItemDataset, suggestion}
    );
  }
  return tct(
    'You’ve exceeded your included volume during this date range and results will be skewed. We can’t collect more [datasetType] until [periodRenewalDate]. [suggestion]',
    {periodRenewalDate, datasetType: traceItemDataset, suggestion}
  );
}

type TraceItemDatasetGS = 'logs' | 'spans';

type Props = {referrer: string; traceItemDataset: TraceItemDatasetGS};

export function QuotaExceededAlert(props: Props) {
  const subscription = useSubscription();

  if (!subscription) {
    return null;
  }

  return <QuotaExceededAlertContent {...props} subscription={subscription} />;
}

function QuotaExceededAlertContent(props: Props & {subscription: Subscription}) {
  const organization = useOrganization();

  const message = useQuotaExceededAlertMessage(
    props.subscription,
    organization,
    props.traceItemDataset,
    props.referrer
  );

  useEffect(() => {
    if (!message) {
      return;
    }

    trackGetsentryAnalytics('performance.quota_exceeded_alert.displayed', {
      organization,
      referrer: props.referrer,
      traceItemDataset: props.traceItemDataset,
    });
  }, [message, organization, props.referrer, props.traceItemDataset]);

  if (!message) {
    return null;
  }

  return (
    <Alert.Container>
      <Alert variant="warning">{message}</Alert>
    </Alert.Container>
  );
}
