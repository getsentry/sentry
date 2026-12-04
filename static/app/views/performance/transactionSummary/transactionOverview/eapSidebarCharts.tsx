import {useMemo, useRef} from 'react';
import {useTheme} from '@emotion/react';

import {Tag} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {ReactEchartsRef} from 'sentry/types/echarts';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {FieldKind} from 'sentry/utils/fields';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useFetchSpanTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {WidgetType} from 'sentry/views/dashboards/types';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {usePrebuiltDashboardUrl} from 'sentry/views/dashboards/utils/usePrebuiltDashboardUrl';
import {WidgetCardDataLoader} from 'sentry/views/dashboards/widgetCard/widgetCardDataLoader';
import {
  SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET,
  SCORE_BREAKDOWN_WHEEL_WIDGET,
} from 'sentry/views/dashboards/widgetLibrary/webVitalsWidgets';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {WheelWidgetVisualization} from 'sentry/views/dashboards/widgets/wheelWidget/wheelWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {useWebVitalsDataset} from 'sentry/views/insights/browser/webVitals/utils/useWebVitalsDataset';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {SpanFields} from 'sentry/views/insights/types';
import {getTermHelp, PerformanceTerm} from 'sentry/views/performance/data';

const REFERRER = 'eap-sidebar-charts';

type Props = {hasWebVitals: boolean; transactionName: string};

export function EAPSidebarCharts({transactionName, hasWebVitals}: Props) {
  return (
    <Stack gap="md">
      {hasWebVitals && <WebVitalsWidget transactionName={transactionName} />}
      <FailureRateWidget transactionName={transactionName} />
    </Stack>
  );
}

function WebVitalsWidget({transactionName}: {transactionName: string}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const hasPrebuiltDashboards = organization.features.includes(
    'dashboards-prebuilt-insights-dashboards'
  );
  const isMetrics = useWebVitalsDataset() === DiscoverDatasets.TRACEMETRICS;
  const template = isMetrics
    ? SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET
    : SCORE_BREAKDOWN_WHEEL_WIDGET;

  const filterValue = useMemo(() => {
    const search = new MutableSearch('');
    search.addFilterValue(SpanFields.TRANSACTION, transactionName);
    return search.formatString();
  }, [transactionName]);

  const dashboardUrl = usePrebuiltDashboardUrl(PrebuiltDashboardId.WEB_VITALS_SUMMARY, {
    filters: {
      globalFilter: [
        {
          dataset: isMetrics ? WidgetType.TRACEMETRICS : WidgetType.SPANS,
          tag: {
            key: SpanFields.TRANSACTION,
            name: SpanFields.TRANSACTION,
            kind: FieldKind.TAG,
          },
          value: filterValue,
        },
      ],
    },
  });

  const widget = useMemo(() => {
    const conditions = new MutableSearch(template.queries[0]!.conditions);
    conditions.addFilterValue('transaction', transactionName);
    return {
      ...template,
      queries: [{...template.queries[0]!, conditions: conditions.formatString()}],
    };
  }, [template, transactionName]);

  return (
    <Widget
      Title={<Widget.WidgetTitle title={t('Performance Score')} />}
      Actions={
        <Widget.WidgetToolbar>
          {hasPrebuiltDashboards && dashboardUrl && (
            <LinkButton to={dashboardUrl} size="sm">
              {t('View Details')}
            </LinkButton>
          )}
        </Widget.WidgetToolbar>
      }
      Visualization={
        <WidgetCardDataLoader widget={widget} selection={selection}>
          {({loading, tableResults, errorMessage}) => {
            if (loading || errorMessage) {
              return <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
            }
            return (
              <WheelWidgetVisualization tableResults={tableResults} widget={widget} />
            );
          }}
        </WidgetCardDataLoader>
      }
      borderless
    />
  );
}

type FailureRateWidgetProps = {transactionName: string};

function FailureRateWidget({transactionName}: FailureRateWidgetProps) {
  const organization = useOrganization();
  const theme = useTheme();
  const {selection} = usePageFilters();
  const chartRef = useRef<ReactEchartsRef>(null);

  const transactionSearch = new MutableSearch('');
  transactionSearch.addFilterValue('transaction', transactionName);
  transactionSearch.addFilterValue('is_transaction', 'true');

  const {
    data: failureRateSeriesData,
    isPending: isFailureRateSeriesPending,
    isError: isFailureRateSeriesError,
  } = useFetchSpanTimeSeries(
    {query: transactionSearch.copy(), yAxis: ['failure_rate()']},
    REFERRER
  );

  const {
    data: failureRateValue,
    isPending: isFailureRateValuePending,
    isError: isFailureRateValueError,
  } = useSpans(
    {
      search: transactionSearch.copy(),
      fields: ['failure_rate()'],
      pageFilters: selection,
    },
    REFERRER
  );

  const failureRateBadge =
    isFailureRateValuePending || isFailureRateValueError ? null : (
      <Tag key="failure-rate-value" variant="danger">
        {formatPercentage(failureRateValue[0]?.['failure_rate()'] ?? 0)}
      </Tag>
    );

  if (isFailureRateSeriesPending || isFailureRateSeriesError) {
    return (
      <Widget
        Title={<Widget.WidgetTitle title={t('Failure Rate')} />}
        TitleBadges={failureRateBadge}
        Visualization={<TimeSeriesWidgetVisualization.LoadingPlaceholder />}
        borderless
      />
    );
  }

  const plottables = failureRateSeriesData.timeSeries.map(
    ts => new Line(ts, {color: theme.colors.red400})
  );

  return (
    <Widget
      Title={<Widget.WidgetTitle title={t('Failure Rate')} />}
      TitleBadges={failureRateBadge}
      Actions={
        <Widget.WidgetToolbar>
          <Widget.WidgetShareMenu chartRef={chartRef} title={t('Failure Rate')} />
          <Widget.WidgetDescription
            title={t('Failure Rate')}
            description={getTermHelp(organization, PerformanceTerm.FAILURE_RATE)}
          />
        </Widget.WidgetToolbar>
      }
      Visualization={
        <TimeSeriesWidgetVisualization ref={chartRef} plottables={plottables} />
      }
      height={200}
      borderless
    />
  );
}
