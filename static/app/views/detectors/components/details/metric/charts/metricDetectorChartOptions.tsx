import type {Theme} from '@emotion/react';
import type {
  CustomSeriesOption,
  GridComponentOption,
  LineSeriesOption,
  XAXisComponentOption,
  YAXisComponentOption,
} from 'echarts';

import type {AreaChartSeries} from 'sentry/components/charts/areaChart';
import {t} from 'sentry/locale';
import type {Series, SeriesDataUnit} from 'sentry/types/echarts';
import type {GroupOpenPeriod} from 'sentry/types/group';
import type {SessionApiResponse} from 'sentry/types/organization';
import {DetectorPriorityLevel} from 'sentry/types/workflowEngine/dataConditions';
import type {MetricDetector} from 'sentry/types/workflowEngine/detectors';
import {getCrashFreeRateSeries} from 'sentry/utils/sessions';
import {
  Dataset,
  type AlertRuleThresholdType,
} from 'sentry/views/alerts/rules/metric/types';
import {
  ALERT_CHART_MIN_MAX_BUFFER,
  alertAxisFormatter,
  SESSION_AGGREGATE_TO_FIELD,
  shouldScaleAlertChart,
} from 'sentry/views/alerts/utils';
import {AlertWizardAlertNames} from 'sentry/views/alerts/wizard/options';
import {getAlertTypeFromAggregateDataset} from 'sentry/views/alerts/wizard/utils';
import {
  createAnomalyThresholdSeries,
  filterAnomalyThresholdSeries,
  getAnomalyThresholdType,
  type AnomalyThresholdDataPoint,
} from 'sentry/views/detectors/utils/anomalyThresholdSeries';
import {convertOpenPeriodsToIncidentPeriods} from 'sentry/views/detectors/utils/convertOpenPeriodsToIncidentPeriods';
import {
  createIncidentMarkerSeries,
  INCIDENT_MARKER_GRID,
  INCIDENT_MARKER_SERIES_ID,
  INCIDENT_MARKER_X_AXIS_CONFIG,
  INCIDENT_MARKER_Y_AXIS,
} from 'sentry/views/detectors/utils/incidentMarkers';
import {isCrashFreeAlert} from 'sentry/views/detectors/utils/isCrashFreeAlert';
import {getMetricDetectorThresholdSeries} from 'sentry/views/detectors/utils/metricDetectorThresholdSeries';
import {shiftSeriesToBucketEnd} from 'sentry/views/detectors/utils/shiftSeriesToBucketEnd';

const OPEN_PERIOD_MARKER_Y_AXIS_INDEX = 1;

export type MetricDetectorChartData = {
  detector: MetricDetector;
  timeseriesData: Series[];
  anomalyThresholds?: AnomalyThresholdDataPoint[];
  comparisonTimeseriesData?: Series[];
  openPeriods?: GroupOpenPeriod[];
};

export interface MetricDetectorChartOption {
  additionalSeries: Array<LineSeriesOption | CustomSeriesOption>;
  additionalYAxes: YAXisComponentOption[];
  grid: GridComponentOption;
  series: AreaChartSeries[];
  xAxis: XAXisComponentOption;
  yAxis: YAXisComponentOption;
}

type OpenPeriodMarkerOptions = Pick<
  MetricDetectorChartOption,
  'additionalSeries' | 'additionalYAxes' | 'grid' | 'xAxis'
>;

interface OpenPeriodMarkerOptionsParams {
  chartEndTimestampMs: number | undefined;
  intervalMs: number;
  openPeriods: GroupOpenPeriod[];
  theme: Theme;
}

function createOpenPeriodMarkerOptions({
  openPeriods,
  intervalMs,
  chartEndTimestampMs,
  theme,
}: OpenPeriodMarkerOptionsParams): OpenPeriodMarkerOptions {
  const incidentPeriods = convertOpenPeriodsToIncidentPeriods({
    openPeriods,
    intervalMs,
    chartEndTimestampMs,
  });

  const openPeriodSegments = incidentPeriods.filter(
    period => period.type !== 'trigger-interval'
  );

  const openPeriodMarkerSeries = createIncidentMarkerSeries({
    incidentPeriods: openPeriodSegments,
    theme,
    seriesId: INCIDENT_MARKER_SERIES_ID,
    seriesName: t('Open Periods'),
    yAxisIndex: OPEN_PERIOD_MARKER_Y_AXIS_INDEX,
    seriesTooltip: undefined,
    markLineTooltip: undefined,
  });

  if (!openPeriodMarkerSeries) {
    return {additionalSeries: [], additionalYAxes: [], xAxis: {}, grid: {}};
  }

  return {
    additionalSeries: [openPeriodMarkerSeries],
    additionalYAxes: [INCIDENT_MARKER_Y_AXIS],
    xAxis: INCIDENT_MARKER_X_AXIS_CONFIG,
    grid: INCIDENT_MARKER_GRID,
  };
}

interface AnomalyBoundSeriesParams {
  anomalyThresholds: AnomalyThresholdDataPoint[];
  intervalSeconds: number;
  series: Series[];
  theme: Theme;
  thresholdType: AlertRuleThresholdType | undefined;
}

function createAnomalyBoundSeries({
  anomalyThresholds,
  intervalSeconds,
  series,
  thresholdType,
  theme,
}: AnomalyBoundSeriesParams): LineSeriesOption[] {
  const anomalyThresholdsAtBucketEnd = anomalyThresholds.map(point => ({
    ...point,
    timestamp: point.timestamp + intervalSeconds,
  }));

  const anomalyThresholdSeries = createAnomalyThresholdSeries({
    anomalyThresholds: anomalyThresholdsAtBucketEnd,
    series,
    theme,
  });

  return filterAnomalyThresholdSeries({anomalyThresholdSeries, thresholdType});
}

function getTimestampMs(point: SeriesDataUnit | undefined): number | undefined {
  return point === undefined ? undefined : new Date(point.name).getTime();
}

export function getMetricDetectorChartOption(
  {
    timeseriesData,
    detector,
    openPeriods = [],
    comparisonTimeseriesData = [],
    anomalyThresholds = [],
  }: MetricDetectorChartData,
  theme: Theme
): MetricDetectorChartOption {
  const criticalCondition = detector.conditionGroup?.conditions?.find(
    condition => condition.conditionResult === DetectorPriorityLevel.HIGH
  );
  const warningCondition = detector.conditionGroup?.conditions?.find(
    condition => condition.conditionResult === DetectorPriorityLevel.MEDIUM
  );

  const dataSource = detector.dataSources[0];
  const snubaQuery = dataSource.queryObj.snubaQuery;

  const timeseriesDataAtBucketEnd = shiftSeriesToBucketEnd(
    timeseriesData,
    snubaQuery.timeWindow
  );

  const series: AreaChartSeries[] = timeseriesDataAtBucketEnd.map(s => s);
  const colors = theme.chart.getColorPalette(0);
  // Ensure series data appears below incident/mark lines
  series[0]!.z = 1;
  series[0]!.color = colors[0];

  const dataArr = timeseriesDataAtBucketEnd[0]!.data;

  let maxSeriesValue = Number.NEGATIVE_INFINITY;
  let minSeriesValue = Number.POSITIVE_INFINITY;

  for (const coord of dataArr) {
    if (coord.value > maxSeriesValue) {
      maxSeriesValue = coord.value;
    }
    if (coord.value < minSeriesValue) {
      minSeriesValue = coord.value;
    }
  }
  // find the lowest value between chart data points, warning threshold,
  // critical threshold and then apply some breathing space
  const minChartValue = shouldScaleAlertChart(snubaQuery.aggregate)
    ? Math.floor(
        Math.min(
          minSeriesValue,
          typeof warningCondition?.comparison === 'number'
            ? warningCondition.comparison
            : Infinity,
          typeof criticalCondition?.comparison === 'number'
            ? criticalCondition.comparison
            : Infinity
        ) / ALERT_CHART_MIN_MAX_BUFFER
      )
    : 0;

  const firstTimestampMs = getTimestampMs(dataArr[0]);

  const lastTimestampMs = getTimestampMs(dataArr.at(-1));

  const openPeriodsOnChart = openPeriods.filter(
    openPeriod =>
      !openPeriod.end ||
      firstTimestampMs === undefined ||
      new Date(openPeriod.end).getTime() > firstTimestampMs
  );

  const openPeriodMarkerOptions = createOpenPeriodMarkerOptions({
    openPeriods: openPeriodsOnChart,
    intervalMs: snubaQuery.timeWindow * 1000,
    chartEndTimestampMs: lastTimestampMs,
    theme,
  });

  const comparisonSeries = shiftSeriesToBucketEnd(
    comparisonTimeseriesData,
    snubaQuery.timeWindow
  );

  const thresholdSeries = getMetricDetectorThresholdSeries({
    aggregate: snubaQuery.aggregate,
    conditions: detector.conditionGroup?.conditions,
    detectionType: detector.config.detectionType,
    theme,
    comparisonSeries,
  });

  const anomalyBoundSeries = createAnomalyBoundSeries({
    anomalyThresholds,
    intervalSeconds: snubaQuery.timeWindow,
    series: timeseriesDataAtBucketEnd,
    thresholdType: getAnomalyThresholdType(detector),
    theme,
  });

  const maxThresholdValue = thresholdSeries.maxValue ?? 0;

  const yAxis: YAXisComponentOption = {
    axisLabel: {
      formatter: (value: number) =>
        alertAxisFormatter(value, series[0]!.seriesName, snubaQuery.aggregate),
    },
    max: isCrashFreeAlert(snubaQuery.dataset)
      ? 100
      : maxThresholdValue > maxSeriesValue
        ? maxThresholdValue
        : undefined,
    min: minChartValue || undefined,
  };

  return {
    series,
    additionalSeries: [
      ...thresholdSeries.additionalSeries,
      ...anomalyBoundSeries,
      ...openPeriodMarkerOptions.additionalSeries,
    ],
    yAxis,
    additionalYAxes: openPeriodMarkerOptions.additionalYAxes,
    xAxis: openPeriodMarkerOptions.xAxis,
    grid: openPeriodMarkerOptions.grid,
  };
}

export function transformSessionResponseToSeries(
  response: SessionApiResponse | null,
  detector: MetricDetector
): MetricDetectorChartData['timeseriesData'] {
  const {aggregate} = detector.dataSources[0].queryObj.snubaQuery;
  const field = SESSION_AGGREGATE_TO_FIELD[aggregate];

  return [
    {
      seriesName:
        AlertWizardAlertNames[
          getAlertTypeFromAggregateDataset({aggregate, dataset: Dataset.SESSIONS})
        ],
      data: field
        ? getCrashFreeRateSeries(response?.groups, response?.intervals, field)
        : [],
    },
  ];
}
