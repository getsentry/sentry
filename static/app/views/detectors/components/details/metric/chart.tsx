import {Fragment, useCallback, useMemo} from 'react';
import {IconInfo} from '@sentry/icons/info';
import {IconWarning} from '@sentry/icons/warning';
import type {YAXisComponentOption} from 'echarts';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';
import {useRenderToString} from '@sentry/scraps/renderToString';
import {Text} from '@sentry/scraps/text';

import {Feature} from 'sentry/components/acl/feature';
import {AreaChart, type AreaChartProps} from 'sentry/components/charts/areaChart';
import {defaultFormatAxisLabel} from 'sentry/components/charts/components/tooltip';
import {ErrorPanel} from 'sentry/components/charts/errorPanel';
import {useChartZoom} from 'sentry/components/charts/useChartZoom';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Series} from 'sentry/types/echarts';
import type {GroupOpenPeriod} from 'sentry/types/group';
import type {EventsStatsData} from 'sentry/types/organization';
import type {MetricDetector, SnubaQuery} from 'sentry/types/workflowEngine/detectors';
import {axisLabelFormatterUsingAggregateOutputType} from 'sentry/utils/discover/charts';
import {decodeScalar} from 'sentry/utils/queryString';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {SampledDataStatus} from 'sentry/views/detectors/components/sampledDataStatus';
import {getDatasetConfig} from 'sentry/views/detectors/datasetConfig/getDatasetConfig';
import {getDetectorDataset} from 'sentry/views/detectors/datasetConfig/getDetectorDataset';
import {useFilteredAnomalyThresholdSeries} from 'sentry/views/detectors/hooks/useFilteredAnomalyThresholdSeries';
import {
  useIncidentMarkers,
  type IncidentPeriod,
} from 'sentry/views/detectors/hooks/useIncidentMarkers';
import {useMetricDetectorAnomalyThresholds} from 'sentry/views/detectors/hooks/useMetricDetectorAnomalyThresholds';
import {useMetricDetectorSeries} from 'sentry/views/detectors/hooks/useMetricDetectorSeries';
import {useMetricDetectorThresholdSeries} from 'sentry/views/detectors/hooks/useMetricDetectorThresholdSeries';
import {useMetricTimestamps} from 'sentry/views/detectors/hooks/useMetricTimestamps';
import {useOpenPeriods} from 'sentry/views/detectors/hooks/useOpenPeriods';
import {getDetectorChartFormatters} from 'sentry/views/detectors/utils/detectorChartFormatting';
import {getOpenPeriodIssuePath} from 'sentry/views/detectors/utils/getOpenPeriodIssuePath';

import {useDetectorChartAxisBounds} from './utils/useDetectorChartAxisBounds';
import {useIsMigratedExtrapolation} from './utils/useIsMigratedExtrapolation';
import {AggregateSummaryTable} from './aggregateSummaryTable';
import {incidentMarklineTooltip, incidentSeriesTooltip} from './chartTooltip';
import {getDetectorOpenInDestination} from './getDetectorOpenInDestination';

/**
 * Shift data points from bucket-start to bucket-end timestamps.
 * The API returns timestamps at the start of each bucket (e.g. 1pm for 1pm–2pm),
 * but we want to display them at the end (2pm) since the value represents
 * the data collected during the preceding interval.
 *
 * The reason we do this for metric charts is that it's important that the data points
 * visually align with the open period markers. If an open period starts at 1pm, it should
 * be vertically aligned with the data point for 12pm-1pm.
 */
function shiftSeriesToBucketEnd(seriesList: Series[], intervalSeconds: number): Series[] {
  const offsetMs = intervalSeconds * 1000;
  return seriesList.map(s => ({
    ...s,
    data: s.data.map(point => ({...point, name: (point.name as number) + offsetMs})),
  }));
}

interface MetricDetectorDetailsChartProps {
  detector: MetricDetector;
}
const CHART_HEIGHT = 180;

interface UseMetricDetectorChartProps {
  detector: MetricDetector;
  openPeriods: GroupOpenPeriod[];
  enabled?: boolean;
  /**
   * Relative time period (e.g., '7d'). Use either statsPeriod or absolute start/end.
   */
  end?: string | null;
  height?: number;
  /**
   * Display a persistent highlight area for the open period with the given ID.
   */
  highlightedOpenPeriodId?: string;
  /**
   * Called when clicking an open period's marker or anywhere within its time range.
   */
  onOpenPeriodClick?: (openPeriod: GroupOpenPeriod) => void;
  onZoom?: (range: {end: number; start: number}) => void;
  refetchPartialScans?: boolean;
  start?: string | null;
  statsPeriod?: string | null;
}

function createTriggerIntervalMarkerData({
  period,
  intervalMs,
}: {
  intervalMs: number;
  period: GroupOpenPeriod;
}): IncidentPeriod {
  return {
    id: period.id,
    end: new Date(period.start).getTime(),
    issueShortId: period.shortId,
    priority: period.activities[0]?.value ?? 'high',
    start: new Date(period.start).getTime() - intervalMs,
    type: 'trigger-interval',
  };
}

function createOpenPeriodMarkerData({
  chartEndTimestampMs,
  period,
}: {
  chartEndTimestampMs: number | undefined;
  period: GroupOpenPeriod;
}): IncidentPeriod[] {
  const endDate = period.end
    ? new Date(period.end).getTime()
    : (chartEndTimestampMs ?? Date.now());

  const segments = period.activities
    .filter(activity => activity.type !== 'closed')
    .map((activity, i) => {
      const activityEndTime = new Date(
        period.activities[i + 1]?.dateCreated ?? period.end ?? endDate
      ).getTime();

      return {
        priority: activity.value,
        end: activityEndTime,
        start: new Date(activity.dateCreated).getTime(),
      };
    });

  return segments.map((segment, i) => ({
    type: i === 0 ? 'open-period-start' : 'open-period-transition',
    end: segment.end,
    id: period.id,
    isOngoing: !period.end && i === segments.length - 1,
    issueShortId: period.shortId,
    name: t('Open Periods'),
    priority: segment.priority ?? 'high',
    start: segment.start,
  }));
}

type UseMetricDetectorChartResult =
  | {
      chartProps: AreaChartProps;
      error: null;
      eventStats: EventsStatsData | undefined;
      isAnomalyThresholdCutOff: boolean;
      isLoading: false;
      isLoadingFullAccuracy: boolean;
      isSampled: boolean;
    }
  | {chartProps: null; error: null; isAnomalyThresholdCutOff: false; isLoading: true}
  | {chartProps: null; error: Error; isAnomalyThresholdCutOff: false; isLoading: false};

export function useMetricDetectorChart({
  detector,
  ...options
}: UseMetricDetectorChartProps) {
  return useMetricQueryChart({
    ...options,
    detector,
    projectId: detector.projectId,
    snubaQuery: detector.dataSources[0].queryObj.snubaQuery,
  });
}

export function useMetricQueryChart({
  projectId,
  snubaQuery,
  statsPeriod,
  start,
  end,
  detector,
  enabled = true,
  disableZoom,
  openPeriods,
  highlightedOpenPeriodId,
  onOpenPeriodClick,
  onZoom,
  height = CHART_HEIGHT,
  refetchPartialScans,
}: Omit<UseMetricDetectorChartProps, 'detector'> & {
  projectId: string;
  snubaQuery: Omit<SnubaQuery, 'id'>;
  detector?: MetricDetector;
  disableZoom?: boolean;
}): UseMetricDetectorChartResult {
  const detectionType = detector?.config.detectionType ?? 'static';
  const comparisonDelta =
    detector?.config.detectionType === 'percent'
      ? detector.config.comparisonDelta
      : undefined;
  const dataset = getDetectorDataset(snubaQuery.dataset, snubaQuery.eventTypes);
  const datasetConfig = getDatasetConfig(dataset);
  const aggregate = datasetConfig.fromApiAggregate(snubaQuery.aggregate);
  // Datasets may summarize the aggregate (e.g. "A + B" for a trace metric equation).
  const query = datasetConfig.toSnubaQueryString(snubaQuery);
  const aggregateSummary = useMemo(
    () => datasetConfig.getAggregateSummary?.(snubaQuery.aggregate),
    [datasetConfig, snubaQuery.aggregate]
  );
  const renderToString = useRenderToString();
  const {
    series,
    comparisonSeries,
    eventStats,
    isLoading,
    isLoadingFullAccuracy,
    isSampled,
    error,
    unit,
    outputType: serverOutputType,
  } = useMetricDetectorSeries({
    detectorDataset: dataset,
    dataset: snubaQuery.dataset,
    extrapolationMode: snubaQuery.extrapolationMode,
    aggregate: snubaQuery.eventTypes.includes(EventTypes.TRACE_ITEM_METRIC)
      ? snubaQuery.aggregate
      : aggregate,
    interval: snubaQuery.timeWindow,
    query,
    environment: snubaQuery.environment,
    projectId,
    eventTypes: snubaQuery.eventTypes,
    comparisonDelta,
    statsPeriod,
    start,
    end,
    options: {enabled},
    refetchPartialScans,
  });

  const chartSeries = useMemo(
    () => shiftSeriesToBucketEnd(series, snubaQuery.timeWindow),
    [series, snubaQuery.timeWindow]
  );
  const metricTimestamps = useMetricTimestamps(series);

  const {maxValue: thresholdMaxValue, additionalSeries: thresholdAdditionalSeries} =
    useMetricDetectorThresholdSeries({
      aggregate,
      conditions: detector?.conditionGroup?.conditions,
      detectionType,
      comparisonSeries,
    });

  const {anomalyThresholdSeries} = useMetricDetectorAnomalyThresholds({
    detectorId: detector?.id ?? '',
    detectionType,
    startTimestamp: metricTimestamps.start,
    endTimestamp: metricTimestamps.end,
    series,
  });

  const filteredAnomalyThresholdSeries = useFilteredAnomalyThresholdSeries({
    anomalyThresholdSeries,
    detector,
  });

  const incidentPeriods = useMemo(() => {
    const lastChartTimestamp = chartSeries[0]?.data.at(-1)?.name;
    let chartEndTimestampMs: number | undefined;
    if (lastChartTimestamp !== undefined) {
      chartEndTimestampMs =
        typeof lastChartTimestamp === 'number'
          ? lastChartTimestamp
          : new Date(lastChartTimestamp).getTime();
    } else if (end) {
      chartEndTimestampMs = new Date(end).getTime();
    }

    return openPeriods.flatMap<IncidentPeriod>(period => [
      createTriggerIntervalMarkerData({period, intervalMs: snubaQuery.timeWindow * 1000}),
      ...createOpenPeriodMarkerData({chartEndTimestampMs, period}),
    ]);
  }, [chartSeries, end, openPeriods, snubaQuery.timeWindow]);

  const handleIncidentMarkerClick = useCallback(
    (context: {period: IncidentPeriod}) => {
      const clickedOpenPeriod = openPeriods.find(({id}) => id === context.period.id);

      if (clickedOpenPeriod) {
        onOpenPeriodClick?.(clickedOpenPeriod);
      }
    },
    [openPeriods, onOpenPeriodClick]
  );

  const openPeriodMarkerResult = useIncidentMarkers({
    incidents: incidentPeriods,
    highlightedIncidentId: highlightedOpenPeriodId,
    seriesName: t('Open Periods'),
    seriesId: '__incident_marker__',
    yAxisIndex: 1, // Use index 1 to avoid conflict with main chart axis
    seriesTooltip: incidentSeriesTooltip,
    markLineTooltip: incidentMarklineTooltip,
    onClick: handleIncidentMarkerClick,
  });

  const chartZoomProps = useChartZoom({usePageDate: true, onZoom, disabled: disableZoom});

  const {maxValue, minValue} = useDetectorChartAxisBounds({
    series,
    thresholdMaxValue,
    aggregate,
  });

  // Check if any anomaly threshold values exceed the chart's upper bound
  const isAnomalyThresholdCutOff = useMemo(() => {
    if (maxValue <= 0) {
      return false;
    }
    return filteredAnomalyThresholdSeries.some(seriesItem => {
      const data = (seriesItem as {data?: Array<[number, number]>}).data;
      if (!data) {
        return false;
      }
      return data.some(([, value]) => value > maxValue);
    });
  }, [filteredAnomalyThresholdSeries, maxValue]);

  const additionalSeries = useMemo(() => {
    const baseSeries = [...thresholdAdditionalSeries, ...filteredAnomalyThresholdSeries];

    // Line series not working well with the custom series type
    baseSeries.push(openPeriodMarkerResult.incidentMarkerSeries as any);
    if (openPeriodMarkerResult.highlightedIncidentAreaSeries) {
      baseSeries.push(openPeriodMarkerResult.highlightedIncidentAreaSeries as any);
    }

    return baseSeries;
  }, [
    thresholdAdditionalSeries,
    filteredAnomalyThresholdSeries,
    openPeriodMarkerResult.incidentMarkerSeries,
    openPeriodMarkerResult.highlightedIncidentAreaSeries,
  ]);

  const yAxes = useMemo(() => {
    const {formatYAxisLabel, outputType} = getDetectorChartFormatters({
      detectionType,
      aggregate,
      unit,
      serverOutputType,
    });

    const isPercentage = outputType === 'percentage';
    // Use calculated max/min values from data and thresholds for appropriate scaling
    const yAxisMax = maxValue > 0 ? maxValue : undefined;
    const yAxisMin = minValue;

    // For percentages, use 2 decimal places
    const customFormatter = (value: number): string => {
      if (isPercentage) {
        return axisLabelFormatterUsingAggregateOutputType(
          value,
          outputType,
          true,
          undefined,
          undefined,
          2
        );
      }
      return formatYAxisLabel(value);
    };

    const mainYAxis: YAXisComponentOption = {
      max: yAxisMax,
      min: yAxisMin,
      axisLabel: {
        // Show max label for percentage but hide for other types to avoid arbitrary values
        showMaxLabel: isPercentage,
        // Format the axis labels with units
        formatter: customFormatter,
      },
      // Disable the y-axis grid lines
      splitLine: {show: false},
    };

    const axes: YAXisComponentOption[] = [mainYAxis];

    if (openPeriodMarkerResult.incidentMarkerYAxis) {
      axes.push(openPeriodMarkerResult.incidentMarkerYAxis);
    }

    return axes;
  }, [
    detectionType,
    aggregate,
    maxValue,
    minValue,
    openPeriodMarkerResult.incidentMarkerYAxis,
    serverOutputType,
    unit,
  ]);

  const grid = useMemo(() => {
    return {
      left: '2px',
      right: '2px',
      top: '12px',
      bottom: '8px',
      ...openPeriodMarkerResult.incidentMarkerGrid,
    };
  }, [openPeriodMarkerResult.incidentMarkerGrid]);

  const chartProps = useMemo<AreaChartProps | null>(() => {
    if (isLoading || error) {
      return null;
    }
    return {
      showTimeInTooltip: true,
      height,
      stacked: false,
      series: chartSeries,
      additionalSeries,
      yAxes: yAxes.length > 1 ? yAxes : undefined,
      yAxis: yAxes.length === 1 ? yAxes[0] : undefined,
      grid,
      xAxis: openPeriodMarkerResult.incidentMarkerXAxis,
      tooltip: {
        // The aggregate series is named after the raw aggregate. Show the summary and
        // the filter it runs under instead, with the labels explained underneath.
        // Threshold series share this tooltip and keep their own names.
        nameFormatter: aggregateSummary
          ? (name, seriesParams) =>
              seriesParams?.seriesName === aggregate
                ? renderToString(
                    <Flex as="span" display="inline-flex" gap="xs" align="baseline">
                      <Text size="sm">{aggregateSummary.expression}</Text>
                      {query ? (
                        <Fragment>
                          <Text size="sm" bold>
                            {t('Where')}
                          </Text>
                          <Text size="sm">{query}</Text>
                        </Fragment>
                      ) : null}
                    </Flex>
                  )
                : name
          : undefined,
        renderSeriesDetails: aggregateSummary
          ? seriesNames =>
              seriesNames.includes(aggregate)
                ? renderToString(
                    // The wrapper absorbs `.tooltip-series > div`, which would otherwise
                    // override the table's grid with flex.
                    <Container paddingTop="md">
                      <AggregateSummaryTable summary={aggregateSummary} />
                    </Container>
                  )
                : ''
          : undefined,
        // Data points are shifted to bucket-end timestamps
        // so we need to subtract the interval to get the bucket-start time.
        formatAxisLabel: (
          value,
          isTimestamp,
          utc,
          showTimeInTooltip,
          addSecondsToTimeFormat,
          bucketSize
        ) =>
          defaultFormatAxisLabel(
            value - snubaQuery.timeWindow * 1000,
            isTimestamp,
            utc,
            showTimeInTooltip,
            addSecondsToTimeFormat,
            bucketSize
          ).toString(),
        valueFormatter: getDetectorChartFormatters({
          detectionType,
          aggregate,
          unit,
          serverOutputType,
        }).formatTooltipValue,
      },
      ...chartZoomProps,
      onChartReady: chart => {
        chartZoomProps.onChartReady(chart);
        openPeriodMarkerResult.onChartReady(chart);
      },
    } satisfies AreaChartProps;
  }, [
    additionalSeries,
    aggregate,
    aggregateSummary,
    chartSeries,
    chartZoomProps,
    detectionType,
    error,
    grid,
    height,
    isLoading,
    openPeriodMarkerResult,
    query,
    renderToString,
    serverOutputType,
    snubaQuery.timeWindow,
    unit,
    yAxes,
  ]);

  if (chartProps) {
    return {
      chartProps,
      eventStats,
      error: null,
      isAnomalyThresholdCutOff,
      isLoading: false,
      isLoadingFullAccuracy,
      isSampled,
    };
  }

  if (error) {
    return {chartProps: null, error, isAnomalyThresholdCutOff: false, isLoading: false};
  }

  return {
    isLoading: true,
    error: null,
    isAnomalyThresholdCutOff: false,
    chartProps: null,
  };
}

interface OpenInButtonProps {
  detector: MetricDetector;
}

function OpenInButton({detector}: OpenInButtonProps) {
  const organization = useOrganization();
  const location = useLocation();
  const snubaQuery = detector.dataSources[0]?.queryObj?.snubaQuery;

  const isUsingMigratedExtrapolationMode = useIsMigratedExtrapolation({
    dataset: getDetectorDataset(snubaQuery?.dataset, snubaQuery?.eventTypes),
    extrapolationMode: snubaQuery?.extrapolationMode,
  });

  if (!snubaQuery) {
    return null;
  }

  const destination = getDetectorOpenInDestination({
    detectorName: detector.name,
    organization,
    projectId: detector.projectId,
    snubaQuery,
    statsPeriod: decodeScalar(location.query.statsPeriod),
    start: decodeScalar(location.query.start),
    end: decodeScalar(location.query.end),
  });

  if (!destination?.to) {
    return null;
  }

  const disabledTooltip = isUsingMigratedExtrapolationMode
    ? t(
        'This detector cannot be opened in Explore until you update thresholds and resave.'
      )
    : undefined;

  return (
    <Feature features="visibility-explore-view">
      <LinkButton
        size="xs"
        to={destination.to}
        disabled={isUsingMigratedExtrapolationMode}
        tooltipProps={{title: disabledTooltip}}
      >
        {destination.buttonText}
      </LinkButton>
    </Feature>
  );
}

function ChartContainer({
  children,
  overflow,
}: {
  children: React.ReactNode;
  overflow?: 'hidden';
}) {
  return (
    <Container borderColor="secondary" radius="md" overflow={overflow}>
      {children}
    </Container>
  );
}

function ChartBody({children}: {children: React.ReactNode}) {
  return <Container padding="lg">{children}</Container>;
}

function ChartFooter({
  detector,
  isAnomalyThresholdCutOff,
  isLoadingFullAccuracy = false,
  isSampled = false,
}: {
  detector: MetricDetector;
  isAnomalyThresholdCutOff?: boolean;
  isLoadingFullAccuracy?: boolean;
  isSampled?: boolean;
}) {
  return (
    <Flex justify="between" align="center" padding="lg" borderTopColor="secondary">
      <Flex align="center" gap="lg">
        <SampledDataStatus
          isLoadingFullAccuracy={isLoadingFullAccuracy}
          isSampled={isSampled}
          size="sm"
        />
        {isAnomalyThresholdCutOff ? (
          <Flex align="center" gap="xs">
            <IconInfo size="xs" variant="muted" />
            <Text size="sm" variant="muted">
              {t('Some anomaly thresholds are outside the chart area')}
            </Text>
          </Flex>
        ) : null}
      </Flex>
      <OpenInButton detector={detector} />
    </Flex>
  );
}

export function MetricDetectorDetailsChart({detector}: MetricDetectorDetailsChartProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const dateParams = normalizeDateTimeParams(location.query);
  const snubaQuery = detector.dataSources[0]?.queryObj?.snubaQuery;

  const destination =
    snubaQuery &&
    getDetectorOpenInDestination({
      detectorName: detector.name,
      organization,
      projectId: detector.projectId,
      snubaQuery,
      statsPeriod: decodeScalar(location.query.statsPeriod),
      start: decodeScalar(location.query.start),
      end: decodeScalar(location.query.end),
    });

  const {data: openPeriods = []} = useOpenPeriods({
    detectorId: detector.id,
    ...dateParams,
  });

  const navigateToOpenPeriodIssue = useCallback(
    (clickedOpenPeriod: GroupOpenPeriod) =>
      navigate(getOpenPeriodIssuePath(clickedOpenPeriod, organization.slug)),
    [navigate, organization.slug]
  );

  const chart = useMetricDetectorChart({
    detector,
    openPeriods,
    onOpenPeriodClick: navigateToOpenPeriodIssue,
    height: CHART_HEIGHT,
    refetchPartialScans: true,
    ...dateParams,
  });
  const {chartProps, isLoading, error} = chart;

  if (isLoading) {
    return (
      <ChartContainer>
        <ChartBody>
          <Flex justify="center" align="center">
            <Placeholder height={`${CHART_HEIGHT}px`} />
          </Flex>
        </ChartBody>
        {destination && <ChartFooter detector={detector} />}
      </ChartContainer>
    );
  }
  if (error || !chartProps) {
    const errorMessage =
      error instanceof RequestError && typeof error?.responseJSON?.detail === 'string'
        ? error.responseJSON.detail
        : null;
    return (
      <ChartContainer overflow="hidden">
        {errorMessage && (
          <Alert system variant="danger">
            {errorMessage}
          </Alert>
        )}
        <ChartBody>
          <Flex justify="center" align="center">
            <ErrorPanel height={`${CHART_HEIGHT - 45}px`}>
              <IconWarning variant="muted" size="lg" />
              <div>{t('Error loading chart data')}</div>
            </ErrorPanel>
          </Flex>
        </ChartBody>
        {destination && <ChartFooter detector={detector} />}
      </ChartContainer>
    );
  }

  return (
    <ChartContainer>
      <ChartBody>
        <AreaChart {...chartProps} />
      </ChartBody>
      {(destination || chart.isSampled) && (
        <ChartFooter
          detector={detector}
          isAnomalyThresholdCutOff={chart.isAnomalyThresholdCutOff}
          isLoadingFullAccuracy={chart.isLoadingFullAccuracy}
          isSampled={chart.isSampled}
        />
      )}
    </ChartContainer>
  );
}
