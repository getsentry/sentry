import {Fragment, useMemo, useState} from 'react';

import {Container, Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {ChartLayersControl} from 'sentry/components/charts/chartLayersControl';
import {useChartLayers} from 'sentry/components/charts/useChartLayers';
import {DroppedDataFilterNote} from 'sentry/components/droppedData/droppedDataFilterNote';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {parseFunction} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {determineSeriesSampleCountAndIsSampled} from 'sentry/utils/timeSeries/determineSeriesSampleCount';
import {getTimeSeriesForQuery} from 'sentry/utils/timeSeries/getTimeSeriesForQuery';
import {useChartInterval} from 'sentry/utils/useChartInterval';
import type {LegendSelection} from 'sentry/views/dashboards/widgets/common/types';
import {formatTimeSeriesLabel} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesLabel';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {
  ChartVisualization,
  useChartVisualizationPlottables,
} from 'sentry/views/explore/components/chart/chartVisualization';
import {ExtrapolationConfidenceFooter} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';
import {
  LowConfidenceTimeSeriesBadge,
  useShowLowConfidenceTimeSeriesBadge,
} from 'sentry/views/explore/components/chart/lowConfidenceTimeSeriesBadge';
import {SamplingWarning} from 'sentry/views/explore/components/chart/samplingWarning';
import {useHasExtrapolationConfidenceFooter} from 'sentry/views/explore/components/chart/useHasExtrapolationConfidenceFooter';
import {ConfidenceFooter} from 'sentry/views/explore/metrics/confidenceFooter';
import {
  doesMetricSupportHeatMapVisualization,
  METRICS_CHART_GROUP,
} from 'sentry/views/explore/metrics/constants';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {canUseMetricsHeatMap} from 'sentry/views/explore/metrics/metricsFlags';
import {
  useMetricLabel,
  useMetricName,
  useMetricVisualize,
  useMetricVisualizes,
  useTraceMetric,
} from 'sentry/views/explore/metrics/metricsQueryParams';
import {useMultiMetricsQueryParams} from 'sentry/views/explore/metrics/multiMetricsQueryParams';
import {
  MINIMIZED_GRAPH_HEIGHT,
  STACKED_GRAPH_HEIGHT,
} from 'sentry/views/explore/metrics/settings';
import {
  createTraceMetricEventsFilter,
  getAggregatesMetricsTotalFilter,
  getEquationMetricsTotalFilter,
} from 'sentry/views/explore/metrics/utils';
import {
  useQueryParamsGroupBys,
  useQueryParamsQuery,
  useQueryParamsTopEventsLimit,
} from 'sentry/views/explore/queryParams/context';
import {isVisualizeEquation} from 'sentry/views/explore/queryParams/visualize';
import {EXPLORE_CHART_TYPE_OPTIONS} from 'sentry/views/explore/spans/charts';
import {useRawCounts} from 'sentry/views/explore/useRawCounts';
import {
  combineConfidenceForSeries,
  getFirstSamplingWarning,
  prettifyAggregation,
} from 'sentry/views/explore/utils';
import {
  ChartType,
  useSynchronizeCharts,
} from 'sentry/views/insights/common/components/chart';
import type {SortedTimeSeries} from 'sentry/views/insights/common/queries/useSortedTimeSeries';
import {GenericWidgetEmptyStateWarning} from 'sentry/views/performance/landing/widgets/components/selectableList';

import {WidgetWrapper} from './styles';

export function getMetricsChartTypeOptions(
  organization: Organization,
  isEquation: boolean,
  metric?: TraceMetric
) {
  if (canUseMetricsHeatMap(organization)) {
    const disabledReason = getVisualizationTypeDisabledReason(isEquation, metric);
    return [
      ...EXPLORE_CHART_TYPE_OPTIONS,
      {
        value: ChartType.HEATMAP,
        label: t('Heatmap'),
        disabled: defined(disabledReason),
        tooltip: disabledReason,
      },
    ];
  }
  return EXPLORE_CHART_TYPE_OPTIONS;
}

function getVisualizationTypeDisabledReason(
  isEquation: boolean,
  metric?: TraceMetric
): string | undefined {
  if (isEquation) {
    return t('Heatmaps are not available for equations.');
  }
  if (!metric) {
    return t('Select a metric to visualize it as a heatmap.');
  }
  if (!doesMetricSupportHeatMapVisualization(metric)) {
    return t('Heatmaps can only visualize distribution metrics.');
  }
  return undefined;
}

interface MetricsGraphProps {
  actions: React.ReactNode;
  timeseriesResult: SortedTimeSeries;
  footerActions?: React.ReactNode;
  isMetricOptionsEmpty?: boolean;
  title?: string;
}

export function MetricsGraph({
  timeseriesResult,
  actions,
  footerActions,
  isMetricOptionsEmpty,
  title,
}: MetricsGraphProps) {
  const metricQueries = useMultiMetricsQueryParams();
  const visualize = useMetricVisualize();
  const visualizes = useMetricVisualizes();

  useSynchronizeCharts(
    metricQueries.length,
    !timeseriesResult.isPending,
    METRICS_CHART_GROUP
  );

  return (
    <Graph
      visualize={visualize}
      visualizes={visualizes}
      timeseriesResult={timeseriesResult}
      actions={actions}
      footerActions={footerActions}
      isMetricOptionsEmpty={isMetricOptionsEmpty}
      title={title}
    />
  );
}

interface GraphProps {
  actions: React.ReactNode;
  timeseriesResult: SortedTimeSeries;
  visualize: ReturnType<typeof useMetricVisualize>;
  visualizes: ReturnType<typeof useMetricVisualizes>;
  footerActions?: React.ReactNode;
  isMetricOptionsEmpty?: boolean;
  title?: string;
}

function Graph({
  timeseriesResult,
  visualize,
  visualizes,
  actions,
  footerActions,
  isMetricOptionsEmpty,
  title,
}: GraphProps) {
  const aggregate = visualize.yAxis;
  const topEventsLimit = useQueryParamsTopEventsLimit();
  const metricLabel = useMetricLabel();
  const metricName = useMetricName();
  const userQuery = useQueryParamsQuery();
  const groupBys = useQueryParamsGroupBys();
  const {selection} = usePageFilters();
  const traceMetric = useTraceMetric();
  const rawMetricCounts = useRawCounts({
    dataset: DiscoverDatasets.TRACEMETRICS,
    enabled:
      Boolean(traceMetric.name) ||
      (isVisualizeEquation(visualize) && Boolean(visualize.expression.text)),
    query: isVisualizeEquation(visualize)
      ? getEquationMetricsTotalFilter(visualize.expression.text)
      : getAggregatesMetricsTotalFilter([aggregate]) ||
        createTraceMetricEventsFilter([traceMetric]),
    normalModeExtrapolated: true,
  });
  const [interval] = useChartInterval();

  // Held here, not in the chart, because the chart remounts when its key
  // (chart type, date range, query, ...) changes and would lose the selection.
  const [legendSelection, setLegendSelection] = useState<LegendSelection>({});

  const chartInfo = useMemo(() => {
    const isTopEvents = defined(topEventsLimit);
    const rawSeries = [
      ...new Set(
        visualizes.flatMap(v =>
          getTimeSeriesForQuery(timeseriesResult.data, v.yAxis, v.transformations)
        )
      ),
    ];

    // When displaying multiple aggregates, simplify the legend labels
    // to just show the function name (e.g., "p50" instead of "p50(metric.name)")
    // For series with groupBy, show "groupByValue : functionName"
    let series = rawSeries;
    if (visualizes.length > 1) {
      series = rawSeries.map(s => {
        const parsed = parseFunction(s.yAxis);
        if (!parsed) {
          return s;
        }

        if (s.groupBy?.length) {
          // Build a custom label combining groupBy values and the function name,
          // using the shared formatter to preserve "(no value)" and release formatting.
          // Clear groupBy so formatTimeSeriesLabel uses yAxis instead
          const groupByLabel = formatTimeSeriesLabel(s);
          return {...s, yAxis: `${groupByLabel} : ${parsed.name}`, groupBy: undefined};
        }

        return {...s, yAxis: parsed.name};
      });
    }

    const samplingMeta = determineSeriesSampleCountAndIsSampled(series, isTopEvents);
    const groups = Object.values(
      Object.groupBy(
        rawSeries.filter(s => !s.meta.isOther),
        s => JSON.stringify(s.groupBy ?? [])
      )
    );
    if (isTopEvents) {
      samplingMeta.sampleCount = groups.reduce(
        (total, group) =>
          total + determineSeriesSampleCountAndIsSampled(group ?? [], false).sampleCount,
        0
      );
    }

    return {
      chartType: visualize.chartType,
      series,
      timeseriesResult,
      yAxis: aggregate,
      confidence: combineConfidenceForSeries(series),
      dataScanned: samplingMeta.dataScanned,
      isSampled: samplingMeta.isSampled,
      sampleCount: samplingMeta.sampleCount,
      samplingMode: undefined,
      topEvents: isTopEvents ? groups.length : undefined,
    };
  }, [visualize.chartType, timeseriesResult, aggregate, topEventsLimit, visualizes]);

  const plottables = useChartVisualizationPlottables(chartInfo);
  const hasExtrapolationConfidenceFooter = useHasExtrapolationConfidenceFooter();

  const chartTitle = useMemo(() => {
    if (visualizes.length > 1) {
      return metricName;
    }
    return title ?? metricLabel ?? prettifyAggregation(aggregate) ?? aggregate;
  }, [aggregate, metricLabel, metricName, visualizes.length, title]);

  const isEmptyEquation = isVisualizeEquation(visualize) && !visualize.expression.text;
  const showEmptyState = isMetricOptionsEmpty && visualize.visible;
  const showEquationPrompt = isEmptyEquation && visualize.visible;
  const showChart = visualize.visible && !isMetricOptionsEmpty && !isEmptyEquation;
  const samplingWarning = showChart
    ? getFirstSamplingWarning(
        visualizes.map(v => v.yAxis),
        timeseriesResult.data,
        chartInfo.dataScanned
      )
    : null;
  const {
    droppedData,
    annotationCounts,
    pinnedAnnotations,
    isAnnotationsLoading,
    layerControl,
    onAnnotationClick,
    showConfidence,
  } = useChartLayers({
    dataset: DiscoverDatasets.TRACEMETRICS,
    interval,
    plottables,
    source: 'explore',
    enabled: showChart,
  });
  const showLowConfidenceTimeSeriesBadge = useShowLowConfidenceTimeSeriesBadge({
    plottables,
    enabled: showChart,
  });
  const height = visualize.visible ? STACKED_GRAPH_HEIGHT : MINIMIZED_GRAPH_HEIGHT;

  // ECharts keeps its toolbox zoom window across option merges, so a chart that
  // stays mounted after a zoom keeps clipping to the old range when the query
  // changes (e.g. switching back to a larger preset). Remounting gives each
  // query a fresh chart instance, matching `LogsGraph`.
  const {period, start, end} = selection.datetime;
  const chartRemountKey = `${period}|${start}|${end}|${userQuery}|${visualizes.map(v => v.yAxis).join(',')}|${visualize.chartType}|${interval}|${topEventsLimit}|${groupBys.join(',')}`;

  return (
    <WidgetWrapper hideFooterBorder>
      <Widget
        Title={<Widget.WidgetTitle title={chartTitle} />}
        TitleBadges={
          samplingWarning || showLowConfidenceTimeSeriesBadge ? (
            <Fragment>
              {samplingWarning ? (
                <SamplingWarning
                  yAxis={samplingWarning.yAxis}
                  reason={samplingWarning.reason}
                />
              ) : null}
              {showLowConfidenceTimeSeriesBadge ? <LowConfidenceTimeSeriesBadge /> : null}
            </Fragment>
          ) : null
        }
        Actions={
          <Fragment>
            {layerControl ? <ChartLayersControl {...layerControl} /> : null}
            {actions}
          </Fragment>
        }
        Visualization={
          showEmptyState ? (
            <GenericWidgetEmptyStateWarning
              message={tct(
                'No application metrics found for this time period. If this is unexpected, try updating your filters or [link:learn more] about how to use application metrics.',
                {
                  link: (
                    <ExternalLink href="https://docs.sentry.io/product/metrics/">
                      {t('learn more')}
                    </ExternalLink>
                  ),
                }
              )}
            />
          ) : showEquationPrompt ? (
            <GenericWidgetEmptyStateWarning
              title={t('Enter an equation to see results')}
              message=""
            />
          ) : showChart ? (
            <ChartVisualization
              key={chartRemountKey}
              legendSelection={legendSelection}
              onLegendSelectionChange={setLegendSelection}
              chartInfo={chartInfo}
              droppedData={droppedData.band}
              plottables={plottables}
              isDroppedDataLoading={droppedData.isLoading}
              annotationCounts={annotationCounts}
              pinnedAnnotations={pinnedAnnotations}
              isAnnotationsLoading={isAnnotationsLoading}
              onAnnotationClick={onAnnotationClick}
              showConfidence={showConfidence}
            />
          ) : undefined
        }
        Footer={
          showChart || footerActions ? (
            <Container containerType="inline-size">
              <Flex align="center" justify="between" gap="md">
                <Flex
                  flex="1"
                  minWidth="0"
                  direction={{zero: 'column', xl: 'row'}}
                  align={{zero: 'start', xl: 'center'}}
                  justify="between"
                  gap={{zero: 'xs', xl: 'md'}}
                >
                  {showChart && hasExtrapolationConfidenceFooter ? (
                    !timeseriesResult.isPending &&
                    !timeseriesResult.isFetching && (
                      <ExtrapolationConfidenceFooter plottables={plottables} />
                    )
                  ) : showChart ? (
                    <ConfidenceFooter
                      chartInfo={chartInfo}
                      isLoading={
                        timeseriesResult.isPending || timeseriesResult.isFetching
                      }
                      hasUserQuery={!!userQuery}
                      rawMetricCounts={rawMetricCounts}
                    />
                  ) : null}
                  {droppedData.filterNote ? (
                    <DroppedDataFilterNote
                      {...droppedData.filterNote}
                      hasUserQuery={!!userQuery}
                      showIcon={{zero: false, xl: true}}
                    />
                  ) : null}
                </Flex>
                {footerActions}
              </Flex>
            </Container>
          ) : undefined
        }
        height={height}
        revealActions="always"
        borderless
      />
    </WidgetWrapper>
  );
}
