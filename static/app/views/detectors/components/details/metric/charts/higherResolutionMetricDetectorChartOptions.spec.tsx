import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {
  GroupOpenPeriodActivityFixture,
  GroupOpenPeriodFixture,
} from 'sentry-fixture/groupOpenPeriod';
import {ThemeFixture} from 'sentry-fixture/theme';

import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import {
  AlertRuleSensitivity,
  AlertRuleThresholdType,
} from 'sentry/views/alerts/rules/metric/types';
import {
  INCIDENT_MARKER_GRID,
  INCIDENT_MARKER_SERIES_ID,
  INCIDENT_MARKER_X_AXIS_CONFIG,
  INCIDENT_MARKER_Y_AXIS,
} from 'sentry/views/detectors/utils/incidentMarkers';

import {getHigherResolutionMetricDetectorChartOption} from './higherResolutionMetricDetectorChartOptions';

const theme = ThemeFixture();

const detector = MetricDetectorFixture({
  conditionGroup: {
    id: '1',
    logicType: DataConditionGroupLogicType.ANY,
    conditions: [
      {
        id: '1',
        type: DataConditionType.GREATER,
        comparison: 10,
        conditionResult: DetectorPriorityLevel.MEDIUM,
      },
      {
        id: '2',
        type: DataConditionType.GREATER,
        comparison: 20,
        conditionResult: DetectorPriorityLevel.HIGH,
      },
      {
        id: '3',
        type: DataConditionType.LESS_OR_EQUAL,
        comparison: 10,
        conditionResult: DetectorPriorityLevel.OK,
      },
    ],
  },
});

const intervalMs = detector.dataSources[0].queryObj.snubaQuery.timeWindow * 1000;

const firstBucketStartMs = Date.parse('2024-01-01T00:00:00Z');

const timeseriesData = [
  {
    seriesName: 'count()',
    data: [
      {name: firstBucketStartMs, value: 3},
      {name: firstBucketStartMs + intervalMs, value: 5},
    ],
  },
];

const percentDetector = MetricDetectorFixture({
  config: {detectionType: 'percent', comparisonDelta: 3600},
  conditionGroup: {
    id: '1',
    logicType: DataConditionGroupLogicType.ANY,
    conditions: [
      {
        id: '1',
        type: DataConditionType.GREATER,
        comparison: 150,
        conditionResult: DetectorPriorityLevel.HIGH,
      },
      {
        id: '2',
        type: DataConditionType.LESS_OR_EQUAL,
        comparison: 120,
        conditionResult: DetectorPriorityLevel.OK,
      },
    ],
  },
});

const comparisonTimeseriesData = [
  {
    seriesName: 'count()',
    data: [
      {name: firstBucketStartMs, value: 10},
      {name: firstBucketStartMs + intervalMs, value: 20},
    ],
  },
];

const anomalyDetector = MetricDetectorFixture({
  config: {detectionType: 'dynamic'},
  conditionGroup: {
    id: '1',
    logicType: DataConditionGroupLogicType.ANY,
    conditions: [
      {
        id: '1',
        type: DataConditionType.ANOMALY_DETECTION,
        comparison: {
          seasonality: 'auto',
          sensitivity: AlertRuleSensitivity.LOW,
          thresholdType: AlertRuleThresholdType.ABOVE,
        },
        conditionResult: DetectorPriorityLevel.HIGH,
      },
    ],
  },
});

const anomalyThresholds = [
  {
    external_alert_id: 1,
    timestamp: firstBucketStartMs / 1000,
    value: 3,
    yhat_lower: 2,
    yhat_upper: 12,
  },
  {
    external_alert_id: 1,
    timestamp: (firstBucketStartMs + intervalMs) / 1000,
    value: 5,
    yhat_lower: 3,
    yhat_upper: 13,
  },
];

const openedActivity = GroupOpenPeriodActivityFixture({
  type: 'opened',
  value: 'high',
  dateCreated: '2024-01-01T00:01:00Z',
});

const closedOpenPeriod = GroupOpenPeriodFixture({
  start: '2024-01-01T00:01:00Z',
  end: '2024-01-01T00:02:00Z',
  isOpen: false,
  activities: [openedActivity],
});

const ongoingOpenPeriod = GroupOpenPeriodFixture({
  start: '2024-01-01T00:01:00Z',
  end: null,
  isOpen: true,
  activities: [openedActivity],
});

const openPeriodOpenedAfterLastDataPoint = GroupOpenPeriodFixture({
  start: '2024-01-01T00:02:30Z',
  end: null,
  isOpen: true,
  activities: [
    GroupOpenPeriodActivityFixture({
      type: 'opened',
      value: 'high',
      dateCreated: '2024-01-01T00:02:30Z',
    }),
  ],
});

const openPeriodBeforeChart = GroupOpenPeriodFixture({
  start: '2023-12-31T23:50:00Z',
  end: '2023-12-31T23:55:00Z',
  isOpen: false,
  activities: [
    GroupOpenPeriodActivityFixture({
      type: 'opened',
      value: 'high',
      dateCreated: '2023-12-31T23:50:00Z',
    }),
  ],
});

const openPeriodMarkerSeries = expect.objectContaining({id: INCIDENT_MARKER_SERIES_ID});

describe('getHigherResolutionMetricDetectorChartOption', () => {
  it('shifts data points to the end of their bucket', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    const timestamps = chartOption.series[0]!.data.map(point => point.name);

    expect(timestamps).toEqual([
      firstBucketStartMs + intervalMs,
      firstBucketStartMs + intervalMs * 2,
    ]);
  });

  it('draws the latest evaluation as the last point when it is later than the data', () => {
    const latestEvaluationMs = firstBucketStartMs + intervalMs * 2 + 30_000;

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {
        detector,
        timeseriesData,
        latestEvaluation: {timestampMs: latestEvaluationMs, value: 25},
      },
      theme
    );

    expect(chartOption.series[0]!.data).toEqual([
      {name: firstBucketStartMs + intervalMs, value: 3},
      {name: firstBucketStartMs + intervalMs * 2, value: 5},
      {name: latestEvaluationMs, value: 25},
    ]);
  });

  it('leaves out a latest evaluation that is not later than the last data point', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {
        detector,
        timeseriesData,
        latestEvaluation: {timestampMs: firstBucketStartMs + intervalMs * 2, value: 25},
      },
      theme
    );

    expect(chartOption.series[0]!.data).toEqual([
      {name: firstBucketStartMs + intervalMs, value: 3},
      {name: firstBucketStartMs + intervalMs * 2, value: 5},
    ]);
  });

  it('draws threshold lines and bands for static detectors', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption.additionalSeries).toEqual([
      expect.objectContaining({markLine: expect.objectContaining({data: [{yAxis: 10}]})}),
      expect.objectContaining({markLine: expect.objectContaining({data: [{yAxis: 20}]})}),
      expect.objectContaining({
        markArea: expect.objectContaining({data: [[{yAxis: -Infinity}, {yAxis: 10}]]}),
      }),
      expect.objectContaining({
        markArea: expect.objectContaining({data: [[{yAxis: 10}, {yAxis: 20}]]}),
      }),
      expect.objectContaining({
        markArea: expect.objectContaining({data: [[{yAxis: 20}, {yAxis: Infinity}]]}),
      }),
    ]);
  });

  it('raises the y-axis to the highest threshold when the metric stays below it', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption.yAxis.max).toBe(20);
  });

  it('makes room on the y-axis for a latest evaluation above the highest threshold', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {
        detector,
        timeseriesData,
        latestEvaluation: {
          timestampMs: firstBucketStartMs + intervalMs * 2 + 30_000,
          value: 25,
        },
      },
      theme
    );

    expect(chartOption.yAxis.max).toBeUndefined();
  });

  it('draws percent change thresholds against the comparison series at bucket end', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector: percentDetector, timeseriesData, comparisonTimeseriesData},
      theme
    );

    const thresholdLines = chartOption.additionalSeries.filter(series =>
      String(series.name).endsWith('Threshold')
    );

    expect(thresholdLines).toEqual([
      expect.objectContaining({
        name: '50% Higher Threshold',
        data: [
          [firstBucketStartMs + intervalMs, 15],
          [firstBucketStartMs + intervalMs * 2, 30],
        ],
      }),
      expect.objectContaining({
        name: '20% Higher Resolution Threshold',
        data: [
          [firstBucketStartMs + intervalMs, 12],
          [firstBucketStartMs + intervalMs * 2, 24],
        ],
      }),
    ]);
  });

  it('draws no percent change thresholds without a comparison series', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector: percentDetector, timeseriesData},
      theme
    );

    expect(chartOption.additionalSeries).toEqual([]);
  });

  it('draws the anomaly bound the detector alerts on, at bucket end', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector: anomalyDetector, timeseriesData, anomalyThresholds},
      theme
    );

    expect(chartOption.additionalSeries).toEqual([
      expect.objectContaining({
        name: 'Upper Threshold',
        data: [
          [firstBucketStartMs + intervalMs, 12],
          [firstBucketStartMs + intervalMs * 2, 13],
        ],
      }),
    ]);
  });

  it('draws no anomaly bounds without anomaly thresholds', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector: anomalyDetector, timeseriesData},
      theme
    );

    expect(chartOption.additionalSeries).toEqual([]);
  });

  it('draws open period markers below the chart on their own hidden axis, without the trigger interval', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData, openPeriods: [closedOpenPeriod]},
      theme
    );

    expect(chartOption.additionalSeries).toContainEqual(
      expect.objectContaining({
        id: INCIDENT_MARKER_SERIES_ID,
        type: 'custom',
        yAxisIndex: 1,
        data: [
          expect.objectContaining({
            type: 'open-period-start',
            priority: 'high',
            start: Date.parse('2024-01-01T00:01:00Z'),
            end: Date.parse('2024-01-01T00:02:00Z'),
          }),
        ],
      })
    );

    expect(chartOption.additionalYAxes).toEqual([INCIDENT_MARKER_Y_AXIS]);

    expect(chartOption.xAxis).toEqual(INCIDENT_MARKER_X_AXIS_CONFIG);

    expect(chartOption.grid).toEqual(INCIDENT_MARKER_GRID);
  });

  it('ends ongoing open periods at the last data point', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData, openPeriods: [ongoingOpenPeriod]},
      theme
    );

    const lastDataPointMs = firstBucketStartMs + intervalMs * 2;

    expect(chartOption.additionalSeries).toContainEqual(
      expect.objectContaining({
        id: INCIDENT_MARKER_SERIES_ID,
        data: [
          expect.objectContaining({
            type: 'open-period-start',
            isOngoing: true,
            end: lastDataPointMs,
          }),
        ],
      })
    );
  });

  it('extends the x-axis to an open period that opens after the last data point', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData, openPeriods: [openPeriodOpenedAfterLastDataPoint]},
      theme
    );

    const openedMs = Date.parse('2024-01-01T00:02:30Z');

    expect(chartOption.xAxis).toEqual({...INCIDENT_MARKER_X_AXIS_CONFIG, max: openedMs});

    expect(chartOption.additionalSeries).toContainEqual(
      expect.objectContaining({
        id: INCIDENT_MARKER_SERIES_ID,
        data: [
          expect.objectContaining({
            type: 'open-period-start',
            isOngoing: true,
            start: openedMs,
            end: openedMs,
          }),
        ],
      })
    );
  });

  it('extends the x-axis to the newest marker when an open period escalates after the last data point', () => {
    const escalatedMs = Date.parse('2024-01-01T00:02:45Z');

    const escalatedOpenPeriod = GroupOpenPeriodFixture({
      start: '2024-01-01T00:02:30Z',
      end: null,
      isOpen: true,
      activities: [
        GroupOpenPeriodActivityFixture({
          type: 'opened',
          value: 'medium',
          dateCreated: '2024-01-01T00:02:30Z',
        }),
        GroupOpenPeriodActivityFixture({
          type: 'status_change',
          value: 'high',
          dateCreated: '2024-01-01T00:02:45Z',
        }),
      ],
    });

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData, openPeriods: [escalatedOpenPeriod]},
      theme
    );

    expect(chartOption.xAxis).toEqual({
      ...INCIDENT_MARKER_X_AXIS_CONFIG,
      max: escalatedMs,
    });
  });

  it('extends the x-axis to an open period that opens just after the latest evaluation', () => {
    const openedMs = Date.parse('2024-01-01T00:02:30Z');

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {
        detector,
        timeseriesData,
        openPeriods: [openPeriodOpenedAfterLastDataPoint],
        latestEvaluation: {timestampMs: openedMs - 500, value: 25},
      },
      theme
    );

    expect(chartOption.xAxis).toEqual({...INCIDENT_MARKER_X_AXIS_CONFIG, max: openedMs});

    expect(chartOption.series[0]!.data.at(-1)).toEqual({name: openedMs - 500, value: 25});
  });

  it('ends the x-axis at a latest evaluation that is later than the newest open period', () => {
    const openedMs = Date.parse('2024-01-01T00:02:30Z');

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {
        detector,
        timeseriesData,
        openPeriods: [openPeriodOpenedAfterLastDataPoint],
        latestEvaluation: {timestampMs: openedMs + 500, value: 25},
      },
      theme
    );

    expect(chartOption.xAxis).toEqual(INCIDENT_MARKER_X_AXIS_CONFIG);

    expect(chartOption.additionalSeries).toContainEqual(
      expect.objectContaining({
        id: INCIDENT_MARKER_SERIES_ID,
        data: [expect.objectContaining({start: openedMs, end: openedMs + 500})],
      })
    );
  });

  it('leaves the x-axis alone when an open period closes after the last data point', () => {
    const openPeriodClosedAfterLastDataPoint = GroupOpenPeriodFixture({
      start: '2024-01-01T00:01:00Z',
      end: '2024-01-01T00:02:30Z',
      isOpen: false,
      activities: [
        openedActivity,
        GroupOpenPeriodActivityFixture({
          type: 'closed',
          value: null,
          dateCreated: '2024-01-01T00:02:30Z',
        }),
      ],
    });

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData, openPeriods: [openPeriodClosedAfterLastDataPoint]},
      theme
    );

    expect(chartOption.xAxis).toEqual(INCIDENT_MARKER_X_AXIS_CONFIG);
  });

  it('ends ongoing open periods at the latest evaluation', () => {
    const latestEvaluationMs = firstBucketStartMs + intervalMs * 2 + 30_000;

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {
        detector,
        timeseriesData,
        openPeriods: [ongoingOpenPeriod],
        latestEvaluation: {timestampMs: latestEvaluationMs, value: 25},
      },
      theme
    );

    expect(chartOption.additionalSeries).toContainEqual(
      expect.objectContaining({
        id: INCIDENT_MARKER_SERIES_ID,
        data: [
          expect.objectContaining({
            type: 'open-period-start',
            isOngoing: true,
            end: latestEvaluationMs,
          }),
        ],
      })
    );
  });

  it('leaves out open periods that ended before the first data point', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData, openPeriods: [openPeriodBeforeChart]},
      theme
    );

    expect(chartOption.additionalSeries).not.toContainEqual(openPeriodMarkerSeries);
  });

  it('leaves the axes alone when there are no open periods', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption.additionalSeries).not.toContainEqual(openPeriodMarkerSeries);

    expect(chartOption.additionalYAxes).toEqual([]);

    expect(chartOption.xAxis).toEqual({});

    expect(chartOption.grid).toEqual({});
  });
});
