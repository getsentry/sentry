import {Fragment} from 'react';
import {useQueryStates} from 'nuqs';

import {Stack} from '@sentry/scraps/layout';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {DocumentationHint} from 'sentry/components/documentationHint';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import {defined} from 'sentry/utils/defined';
import {useDatePageFilterProps} from 'sentry/utils/useDatePageFilterProps';
import {useMaxPickableDays} from 'sentry/utils/useMaxPickableDays';
import {useOrganization} from 'sentry/utils/useOrganization';
import {ExploreSavedQueryBreadcrumbs} from 'sentry/views/explore/components/exploreSavedQueryBreadcrumbs';
import {useGetSavedQuery} from 'sentry/views/explore/hooks/useGetSavedQueries';
import {useIsOrganizationFeatureLoading} from 'sentry/views/explore/hooks/useIsOrganizationFeatureLoading';
import {useVisitQuery} from 'sentry/views/explore/hooks/useVisitQuery';
import {parseAsScalar} from 'sentry/views/explore/queryParams/parsers';
import {ID_KEY, TITLE_KEY} from 'sentry/views/explore/queryParams/savedQuery';
import {useOnboardingProject} from 'sentry/views/insights/common/queries/useOnboardingProject';
import {TopBar} from 'sentry/views/navigation/topBar';

import {MetricsTabOnboarding} from './metricsOnboarding';
import {MetricsTabContent} from './metricsTab';
import {MultiMetricsQueryParamsProvider} from './multiMetricsQueryParams';

const METRICS_TITLE = t('Application Metrics');

export default function MetricsContent() {
  const organization = useOrganization();
  const onboardingProject = useOnboardingProject({property: 'hasTraceMetrics'});
  const maxPickableDays = useMaxPickableDays({
    dataCategories: [DataCategory.TRACE_METRICS],
  });
  const rangeFeatureLoading = useIsOrganizationFeatureLoading(
    'tracemetrics-90-day-range'
  );
  const datePageFilterProps = useDatePageFilterProps(maxPickableDays);

  // PageFiltersContainer clamps the URL's date range on mount and never raises it,
  // so wait until the limits are final (e.g. the subscription has loaded).
  if (rangeFeatureLoading || maxPickableDays.isLoading) {
    return (
      <SentryDocumentTitle title={METRICS_TITLE} orgSlug={organization?.slug}>
        <Stack flex={1} padding="2xl 3xl">
          <LoadingIndicator />
        </Stack>
      </SentryDocumentTitle>
    );
  }

  return (
    <SentryDocumentTitle title={METRICS_TITLE} orgSlug={organization?.slug}>
      <PageFiltersContainer
        maxPickableDays={datePageFilterProps.maxPickableDays}
        defaultSelection={
          datePageFilterProps.defaultPeriod
            ? {
                datetime: {
                  period: datePageFilterProps.defaultPeriod,
                  start: null,
                  end: null,
                  utc: null,
                },
              }
            : undefined
        }
      >
        <AnalyticsArea name="explore.metrics">
          <Stack flex={1}>
            <MultiMetricsQueryParamsProvider>
              <MetricsHeader />
              {defined(onboardingProject) ? (
                <MetricsTabOnboarding
                  organization={organization}
                  project={onboardingProject}
                  datePageFilterProps={datePageFilterProps}
                />
              ) : (
                <MetricsTabContent datePageFilterProps={datePageFilterProps} />
              )}
            </MultiMetricsQueryParamsProvider>
          </Stack>
        </AnalyticsArea>
      </PageFiltersContainer>
    </SentryDocumentTitle>
  );
}

const metricsFeedbackOptions = {
  messagePlaceholder: t('How can we make application metrics work better for you?'),
  tags: {'feedback.source': 'metrics-listing', 'feedback.owner': 'performance'},
};

function MetricsHeader() {
  const [savedQueryParams] = useQueryStates({
    [ID_KEY]: parseAsScalar,
    [TITLE_KEY]: parseAsScalar,
  });
  const pageId = savedQueryParams[ID_KEY] ?? undefined;
  const title = savedQueryParams[TITLE_KEY];
  const organization = useOrganization();
  const {data: savedQuery} = useGetSavedQuery(pageId);
  const hasSavedQueryTitle =
    defined(pageId) && defined(savedQuery) && savedQuery.name.length > 0;

  useVisitQuery(pageId);

  const documentTitle = hasSavedQueryTitle ? (
    <SentryDocumentTitle
      title={`${savedQuery.name} — ${METRICS_TITLE}`}
      orgSlug={organization?.slug}
    />
  ) : null;

  return (
    <Fragment>
      {documentTitle}
      {defined(pageId) && title ? (
        <ExploreSavedQueryBreadcrumbs
          surface="metrics"
          savedQueryId={pageId}
          title={title}
        />
      ) : (
        <TopBar.Slot
          name="breadcrumbs"
          title={{
            type: 'page-title',
            label: title || METRICS_TITLE,
            labelTooltip: (
              <DocumentationHint docsUrl="https://docs.sentry.io/product/metrics/">
                {t(
                  'Track critical application signals using counters, gauges, and distributions.'
                )}
              </DocumentationHint>
            ),
          }}
        />
      )}
      <TopBar.Slot name="feedback" feedbackOptions={metricsFeedbackOptions} />
    </Fragment>
  );
}
