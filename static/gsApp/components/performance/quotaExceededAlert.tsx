import {useEffect} from 'react';
import moment from 'moment-timezone';

import {Alert} from '@sentry/scraps/alert';
import {formatDateTime, type DateTimeOptions} from '@sentry/scraps/dateTime';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {tct} from 'sentry/locale';
import {DataCategory, type PageFilterDatetime} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {parsePeriodToHours} from 'sentry/utils/duration/parsePeriodToHours';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  getProfilingBudgetOption,
  ProfilingBudgetAction,
} from 'getsentry/components/profiling/alerts';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {usePerformanceUsageStats} from 'getsentry/overrides/performance/usePerformanceUsageStats';
import type {Subscription} from 'getsentry/types';
import {getCategoryInfoFromPlural} from 'getsentry/utils/dataCategory';
import {BudgetUsage, checkBudgetUsageFor} from 'getsentry/utils/profiling';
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

const PROFILE_DURATION_CATEGORIES = [
  DataCategory.PROFILE_DURATION,
  DataCategory.PROFILE_DURATION_UI,
] as const;

// Transaction-based profiles are dropped as `profile`, continuous profiles as chunks.
const PROFILE_USAGE_CATEGORIES = ['profile', 'profile_chunk', 'profile_chunk_ui'];

function useQuotaExceededAlertMessage(
  subscription: Subscription,
  organization: Organization,
  traceItemDataset: TraceItemDatasetGS,
  referrer: string
) {
  const {selection} = usePageFilters();

  let hasExceededExploreItemUsageLimit = false;
  const exceededProfileCategories = PROFILE_DURATION_CATEGORIES.filter(
    category => subscription.categories?.[category]?.usageExceeded
  );

  const dataCategories = subscription?.categories;
  if (dataCategories) {
    if (traceItemDataset === 'logs') {
      if ('logBytes' in dataCategories) {
        hasExceededExploreItemUsageLimit =
          dataCategories.logBytes?.usageExceeded || false;
      }
    } else if (traceItemDataset === 'spans') {
      if ('transactions' in dataCategories) {
        hasExceededExploreItemUsageLimit =
          dataCategories.transactions?.usageExceeded || false;
      } else if ('spans' in dataCategories) {
        hasExceededExploreItemUsageLimit = dataCategories.spans?.usageExceeded || false;
      }
    } else if (traceItemDataset === 'profiles') {
      hasExceededExploreItemUsageLimit = exceededProfileCategories.length > 0;
    }
  }

  const {data: performanceUsageStats} = usePerformanceUsageStats({
    organization,
    dateRange: selection.datetime,
    projectIds: selection.projects,
    categories: traceItemDataset === 'profiles' ? PROFILE_USAGE_CATEGORIES : undefined,
  });

  // Check if events were dropped due to exceeding the transaction/spans quota
  const droppedEventsCount = performanceUsageStats?.totals['sum(quantity)'] || 0;

  if (droppedEventsCount === 0 || !hasExceededExploreItemUsageLimit || !subscription) {
    return null;
  }

  if (traceItemDataset === 'profiles') {
    const noBudgetCategories = exceededProfileCategories.filter(
      category => checkBudgetUsageFor(subscription, category) === BudgetUsage.UNAVAILABLE
    );
    const [dataCategory] = noBudgetCategories;
    if (dataCategory) {
      const budgetOption = getProfilingBudgetOption(subscription, dataCategory);
      return (
        <Stack gap="md" align="start">
          <Text>
            {tct(
              'Profiles are being dropped because your plan has no [budgetTerm] budget for [products].',
              {
                budgetTerm: subscription.planDetails.budgetTerm,
                products: oxfordizeArray(
                  noBudgetCategories.map(
                    category =>
                      getCategoryInfoFromPlural(category)?.productName ?? category
                  )
                ),
              }
            )}
          </Text>
          {budgetOption && (
            <ProfilingBudgetAction
              budgetOption={budgetOption}
              dataCategory={dataCategory}
              organization={organization}
              referrer={referrer}
              source={referrer}
              subscription={subscription}
            />
          )}
        </Stack>
      );
    }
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

  const datasetType = traceItemDataset;

  if (!formattedDateRange) {
    return subscription?.onDemandBudgets?.enabled
      ? tct(
          "You've exceeded your [budgetType] budget during this date range and results will be skewed. We can’t collect more [datasetType] until [subscriptionRenewalDate]. If you need more, [billingPageLink:increase your [budgetType] budget].",
          {
            budgetType: subscription.planDetails.budgetTerm,
            periodRenewalDate,
            billingPageLink,
            datasetType,
          }
        )
      : tct(
          "You've exceeded your reserved volumes during this date range and results will be skewed. We can’t collect more [datasetType] until [periodRenewalDate]. If you need more, [billingPageLink:increase your reserved volumes].",
          {periodRenewalDate, billingPageLink, datasetType}
        );
  }

  const {period} = selection.datetime;
  return subscription?.onDemandBudgets?.enabled
    ? tct(
        'You’ve exceeded your [budgetType] budget during this date range and results will be skewed. We can’t collect more [datasetType] until [periodRenewalDate]. [rest]',
        {
          budgetType: subscription.planDetails.budgetTerm,
          periodRenewalDate,
          datasetType,
          rest: period
            ? tct(
                'If you need more, [billingPageLink: increase your [budgetType] budget] or adjust your date range prior to [formattedDateRange].',
                {
                  billingPageLink,
                  budgetType: subscription.planDetails.budgetTerm,
                  formattedDateRange,
                }
              )
            : tct(
                'If you need more, [billingPageLink: increase your [budgetType] budget] or adjust your date range before or after [formattedDateRange].',
                {
                  billingPageLink,
                  budgetType: subscription.planDetails.budgetTerm,
                  formattedDateRange,
                }
              ),
        }
      )
    : tct(
        'You’ve exceeded your reserved volumes during this date range and results will be skewed. We can’t collect more [datasetType] until [periodRenewalDate]. [rest]',
        {
          periodRenewalDate,
          datasetType,
          rest: period
            ? tct(
                'If you need more, [billingPageLink: increase your reserved volumes] or adjust your date range prior to [formattedDateRange].',
                {billingPageLink, formattedDateRange}
              )
            : tct(
                'If you need more, [billingPageLink: increase your reserved volumes] or adjust your date range before or after [formattedDateRange].',
                {billingPageLink, formattedDateRange}
              ),
        }
      );
}

type TraceItemDatasetGS = 'logs' | 'spans' | 'profiles';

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
