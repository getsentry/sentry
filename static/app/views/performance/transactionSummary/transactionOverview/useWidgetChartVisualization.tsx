import {useTheme} from '@emotion/react';
import {useQueryState} from 'nuqs';

import {getInterval} from 'sentry/components/charts/utils';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {parseFunction} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {
  useFetchEventsTimeSeries,
  useFetchSpanTimeSeries,
} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useReleaseStats} from 'sentry/utils/useReleaseStats';
import {formatTraceMetricsFunction} from 'sentry/views/dashboards/datasetConfig/formatTraceMetricsFunction';
import {webVitalP75Field} from 'sentry/views/dashboards/utils/webVitalTraceMetricFields';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {parseAsScalar} from 'sentry/views/explore/queryParams/parsers';
import type {WebVitals} from 'sentry/views/insights/browser/webVitals/types';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {SpanFields} from 'sentry/views/insights/types';
import {
  filterToColor,
  type SpanOperationBreakdownFilter,
} from 'sentry/views/performance/transactionSummary/filter';
import {EAP_WEB_VITALS} from 'sentry/views/performance/transactionSummary/transactionVitals/constants';

import {Chart as DurationPercentileChart} from './durationPercentileChart/chart';
import {transformData} from './durationPercentileChart/utils';
import {EAPWidgetType} from './eapWidgetTypes';

const REFERRER = 'transaction-summary-charts-widget';

type Options = {query: string; selectedWidget: EAPWidgetType; transactionName: string};

/**
 * Returns the representative visualization for the selected widget. Handles data fetching, error handling, and loading states.
 *
 * @param options
 * @returns Visualization
 */
export function useWidgetChartVisualization({
  selectedWidget,
  transactionName,
  query,
}: Options): React.ReactNode {
  const durationBreakdownVisualization = useDurationBreakdownVisualization({
    enabled: selectedWidget === EAPWidgetType.DURATION_BREAKDOWN,
    transactionName,
    query,
  });

  const durationPercentilesVisualization = useDurationPercentilesVisualization({
    enabled: selectedWidget === EAPWidgetType.DURATION_PERCENTILES,
    transactionName,
    query,
  });

  const webVitalsVisualization = useWebVitalsVisualization({
    enabled: selectedWidget === EAPWidgetType.WEB_VITALS,
    transactionName,
    query,
  });

  if (selectedWidget === EAPWidgetType.DURATION_BREAKDOWN) {
    return durationBreakdownVisualization;
  }

  if (selectedWidget === EAPWidgetType.DURATION_PERCENTILES) {
    return durationPercentilesVisualization;
  }

  if (selectedWidget === EAPWidgetType.WEB_VITALS) {
    return webVitalsVisualization;
  }

  return <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
}

function useUrlLegendSelection() {
  const [unselectedSeries, setUnselectedSeries] = useQueryState(
    'unselectedSeries',
    parseAsStringArray
  );
  const legendSelection = Object.fromEntries(
    unselectedSeries.map(series => [series, false])
  );
  const onLegendSelectionChange = (selected: Record<string, boolean>) => {
    setUnselectedSeries(
      Object.keys(selected).filter(key => !selected[key]),
      {history: 'push'}
    );
  };
  return {legendSelection, onLegendSelectionChange};
}

type DurationBreakdownVisualizationOptions = {
  enabled: boolean;
  query: string;
  transactionName: string;
};

function useDurationBreakdownVisualization({
  enabled,
  transactionName,
  query,
}: DurationBreakdownVisualizationOptions) {
  const [spanCategoryUrlParam] = useQueryState(SpanFields.SPAN_CATEGORY, parseAsScalar);
  const {legendSelection, onLegendSelectionChange} = useUrlLegendSelection();
  const {selection} = usePageFilters();

  const {releases: releasesWithDate} = useReleaseStats(selection);
  const releases =
    releasesWithDate?.map(({date, version}) => ({timestamp: date, version})) ?? [];

  const newQuery = new MutableSearch(query);
  newQuery.addFilterValue('transaction', transactionName);
  newQuery.addFilterValue('is_transaction', '1');

  // If a span category is selected, the chart will focus on that span category rather than just the segment span
  if (spanCategoryUrlParam) {
    newQuery.addFilterValue('span.category', spanCategoryUrlParam);
    newQuery.removeFilterValue('is_transaction', '1');
  }

  const {
    data: spanSeriesData,
    isPending: isSpanSeriesPending,
    isError: isSpanSeriesError,
  } = useFetchSpanTimeSeries(
    {
      yAxis: [
        'avg(span.duration)',
        'p100(span.duration)',
        'p99(span.duration)',
        'p95(span.duration)',
        'p75(span.duration)',
        'p50(span.duration)',
      ],
      query: newQuery,
      interval: getInterval(selection.datetime, 'high'),
      enabled,
    },
    REFERRER
  );

  if (!enabled) {
    return null;
  }

  if (isSpanSeriesPending || isSpanSeriesError) {
    return <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  }

  const plottables =
    spanSeriesData?.timeSeries.map(series => {
      const name = `${parseFunction(series.yAxis)?.name}()`;
      return new Line(series, {name, alias: name});
    }) ?? [];

  return (
    <TimeSeriesWidgetVisualization
      plottables={plottables}
      releases={releases}
      showReleaseAs="bubble"
      legendSelection={legendSelection}
      onLegendSelectionChange={onLegendSelectionChange}
    />
  );
}

type DurationPercentilesVisualizationOptions = {
  enabled: boolean;
  query: string;
  transactionName: string;
};

function useDurationPercentilesVisualization({
  enabled,
  transactionName,
  query,
}: DurationPercentilesVisualizationOptions) {
  const {selection} = usePageFilters();
  const theme = useTheme();

  const [spanCategoryUrlParam] = useQueryState(SpanFields.SPAN_CATEGORY, parseAsScalar);

  const newQuery = new MutableSearch(query);
  newQuery.addFilterValue('transaction', transactionName);
  newQuery.addFilterValue('is_transaction', '1');

  const {
    data: durationPercentilesData,
    isPending: isDurationPercentilesPending,
    isError: isDurationPercentilesError,
  } = useSpans(
    {
      fields: [
        'p50(span.duration)',
        'p75(span.duration)',
        'p90(span.duration)',
        'p95(span.duration)',
        'p99(span.duration)',
        'p100(span.duration)',
      ],
      search: newQuery,
      pageFilters: selection,
      enabled,
    },
    REFERRER
  );

  if (isDurationPercentilesPending || isDurationPercentilesError) {
    return <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  }

  const colors = () =>
    spanCategoryUrlParam === null
      ? theme.chart.getColorPalette(1)
      : [filterToColor(spanCategoryUrlParam as SpanOperationBreakdownFilter, theme)];

  return (
    <DurationPercentileChart
      series={transformData(durationPercentilesData, false, /p(\d+)\(/)}
      colors={colors}
    />
  );
}

type WebVitalsVisualizationOptions = {
  enabled: boolean;
  query: string;
  transactionName: string;
};

function useWebVitalsVisualization({
  enabled,
  transactionName,
  query,
}: WebVitalsVisualizationOptions) {
  const {legendSelection, onLegendSelectionChange} = useUrlLegendSelection();
  const {selection} = usePageFilters();
  const organization = useOrganization();
  const isMetrics = organization.features.includes('dashboards-web-vitals-trace-metrics');

  const {releases: releasesWithDate} = useReleaseStats(selection);
  const releases =
    releasesWithDate?.map(({date, version}) => ({timestamp: date, version})) ?? [];

  const newQuery = new MutableSearch(query);
  newQuery.addFilterValue('transaction', transactionName);
  if (!isMetrics) {
    newQuery.addFilterValue('is_transaction', '1');
  }

  const {
    data: seriesData,
    isPending: isSeriesPending,
    isError: isSeriesError,
  } = useFetchEventsTimeSeries(
    isMetrics ? DiscoverDatasets.TRACEMETRICS : DiscoverDatasets.SPANS,
    {
      yAxis: EAP_WEB_VITALS.map(vital =>
        isMetrics
          ? webVitalP75Field(vital.replace('measurements.', '') as WebVitals)
          : `p75(${vital})`
      ),
      query: newQuery,
      interval: getInterval(selection.datetime, 'high'),
      enabled,
    },
    REFERRER
  );

  if (!enabled) {
    return null;
  }

  if (isSeriesPending || isSeriesError) {
    return <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  }

  const plottables =
    seriesData?.timeSeries.map(series =>
      isMetrics
        ? new Line(series, {alias: formatTraceMetricsFunction(series.yAxis)})
        : new Line(series)
    ) ?? [];

  return (
    <TimeSeriesWidgetVisualization
      plottables={plottables}
      releases={releases}
      showReleaseAs="bubble"
      legendSelection={legendSelection}
      onLegendSelectionChange={onLegendSelectionChange}
    />
  );
}
