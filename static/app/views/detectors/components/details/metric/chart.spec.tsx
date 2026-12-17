import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {EventsStatsFixture} from 'sentry-fixture/events';
import {
  GroupOpenPeriodActivityFixture,
  GroupOpenPeriodFixture,
} from 'sentry-fixture/groupOpenPeriod';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderHookWithProviders,
  screen,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import {
  AlertRuleSensitivity,
  AlertRuleThresholdType,
} from 'sentry/views/alerts/rules/metric/types';

import {MetricDetectorDetailsChart, useMetricDetectorChart} from './chart';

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
          sensitivity: AlertRuleSensitivity.HIGH,
          seasonality: 'auto',
          thresholdType: AlertRuleThresholdType.ABOVE_AND_BELOW,
        },
        conditionResult: DetectorPriorityLevel.HIGH,
      },
    ],
  },
});

describe('MetricDetectorDetailsChart', () => {
  const detector = MetricDetectorFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/open-periods/',
      body: [],
    });
  });

  it('displays error alert and error panel when API request fails', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {detail: 'Invalid query: xyz'},
      statusCode: 400,
    });

    render(<MetricDetectorDetailsChart detector={detector} />);

    expect(await screen.findByText('Invalid query: xyz')).toBeInTheDocument();
    expect(screen.getByText('Error loading chart data')).toBeInTheDocument();
  });

  it('refetches at full accuracy when the first scan is partial', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 0}]]], meta: {dataScanned: 'partial'}},
    });
    const fullAccuracyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      body: {data: [[1, [{count: 100}]]], meta: {dataScanned: 'full'}},
    });

    render(<MetricDetectorDetailsChart detector={detector} />);

    await waitFor(() => expect(fullAccuracyRequest).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.queryByText(/Showing sampled data/)).not.toBeInTheDocument()
    );
  });

  it('labels the chart as sampled when the full accuracy query fails', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 0}]]], meta: {dataScanned: 'partial'}},
    });
    const fullAccuracyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      statusCode: 400,
      body: {detail: 'Query timed out'},
    });

    render(<MetricDetectorDetailsChart detector={detector} />);

    expect(
      await screen.findByText(
        'Showing sampled data, which may differ from what the monitor evaluates'
      )
    ).toBeInTheDocument();
    expect(fullAccuracyRequest).toHaveBeenCalled();
  });

  describe('anomaly threshold cutoff message', () => {
    const organization = OrganizationFixture({features: ['visibility-explore-view']});

    const baseTimestamp = Date.now() / 1000;
    const CUTOFF_MESSAGE = 'Some anomaly thresholds are outside the chart area';

    function mockChartData() {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-stats/',
        body: {data: [[baseTimestamp, [{count: 100}]]]},
      });
    }

    function mockAnomalyData(yhatUpper: number) {
      MockApiClient.addMockResponse({
        url: `/organizations/org-slug/detectors/${anomalyDetector.id}/anomaly-data/`,
        body: {
          data: [
            {timestamp: baseTimestamp, value: 50, yhat_upper: yhatUpper, yhat_lower: 10},
          ],
        },
      });
    }

    it('does not show cutoff message when thresholds are within chart bounds', async () => {
      mockChartData();
      mockAnomalyData(105); // Within bounds (max 100 + 10% padding = 110)

      render(<MetricDetectorDetailsChart detector={anomalyDetector} />, {organization});

      expect(
        await screen.findByRole('button', {name: 'Open in Explore'})
      ).toBeInTheDocument();
      expect(screen.queryByText(CUTOFF_MESSAGE)).not.toBeInTheDocument();
    });

    it('shows cutoff message when thresholds exceed chart bounds', async () => {
      mockChartData();
      mockAnomalyData(500); // yhat_upper exceeds bounds (max ~110)

      render(<MetricDetectorDetailsChart detector={anomalyDetector} />, {organization});

      expect(await screen.findByText(CUTOFF_MESSAGE)).toBeInTheDocument();
    });
  });
});

describe('useMetricDetectorChart', () => {
  const detector = MetricDetectorFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('extends an active open period to the end of the chart', async () => {
    const intervalSeconds = detector.dataSources[0].queryObj.snubaQuery.timeWindow;
    const lastBucketStartSeconds = Date.parse('2026-09-22T17:30:00Z') / 1000;
    const openPeriod = GroupOpenPeriodFixture({
      end: null,
      isOpen: true,
      start: '2026-09-22T17:29:00Z',
      activities: [
        GroupOpenPeriodActivityFixture({
          dateCreated: '2026-09-22T17:29:00Z',
          type: 'opened',
          value: 'medium',
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: EventsStatsFixture({
        data: [
          [lastBucketStartSeconds - intervalSeconds, [{count: 10}]],
          [lastBucketStartSeconds, [{count: 20}]],
        ],
      }),
    });

    const {result} = renderHookWithProviders(() =>
      useMetricDetectorChart({detector, openPeriods: [openPeriod]})
    );

    await waitFor(() => {
      const chartEndTimestampMs = result.current.chartProps?.series[0]?.data.at(-1)?.name;
      const openPeriodSeries = result.current.chartProps?.additionalSeries?.find(
        series => series.name === 'Open Periods'
      );

      expect(chartEndTimestampMs).toEqual(expect.any(Number));
      expect(openPeriodSeries).toMatchObject({
        data: expect.arrayContaining([
          expect.objectContaining({
            end: chartEndTimestampMs,
            id: openPeriod.id,
            type: 'open-period-start',
          }),
        ]),
      });
    });
  });

  it('plots percent change thresholds at the same timestamps as the metric line', async () => {
    const percentDetector = MetricDetectorFixture({
      config: {detectionType: 'percent', comparisonDelta: 3600},
      conditionGroup: {
        id: '1',
        logicType: DataConditionGroupLogicType.ANY,
        conditions: [
          {
            id: '1',
            type: DataConditionType.GREATER,
            comparison: 110,
            conditionResult: DetectorPriorityLevel.HIGH,
          },
        ],
      },
    });

    const intervalSeconds = percentDetector.dataSources[0].queryObj.snubaQuery.timeWindow;

    const lastBucketStartSeconds = Date.parse('2026-09-22T17:30:00Z') / 1000;

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: EventsStatsFixture({
        data: [
          [lastBucketStartSeconds - intervalSeconds, [{count: 10, comparisonCount: 8}]],
          [lastBucketStartSeconds, [{count: 20, comparisonCount: 16}]],
        ],
      }),
    });

    const {result} = renderHookWithProviders(() =>
      useMetricDetectorChart({detector: percentDetector, openPeriods: []})
    );

    await waitFor(() => {
      expect(result.current.chartProps).not.toBeNull();
    });

    const metricLineTimestamps = result.current.chartProps?.series[0]?.data.map(
      point => point.name
    );

    const thresholdLine = result.current.chartProps?.additionalSeries?.find(
      series => series.name === '10% Higher Threshold'
    );

    expect(metricLineTimestamps).toHaveLength(2);

    expect(thresholdLine).toMatchObject({
      data: [
        [metricLineTimestamps?.[0], expect.closeTo(8.8)],
        [metricLineTimestamps?.[1], expect.closeTo(17.6)],
      ],
    });
  });

  it('plots anomaly bounds at the same timestamps as the metric line', async () => {
    const intervalSeconds = anomalyDetector.dataSources[0].queryObj.snubaQuery.timeWindow;

    const lastBucketStartSeconds = Date.parse('2026-09-22T17:30:00Z') / 1000;

    const bucketStartsSeconds = [
      lastBucketStartSeconds - intervalSeconds,
      lastBucketStartSeconds,
    ];

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: EventsStatsFixture({
        data: bucketStartsSeconds.map(timestamp => [timestamp, [{count: 10}]]),
      }),
    });

    MockApiClient.addMockResponse({
      url: `/organizations/org-slug/detectors/${anomalyDetector.id}/anomaly-data/`,
      body: {
        data: bucketStartsSeconds.map(timestamp => ({
          external_alert_id: 1,
          timestamp,
          value: 10,
          yhat_upper: 20,
          yhat_lower: 5,
        })),
      },
    });

    const {result} = renderHookWithProviders(() =>
      useMetricDetectorChart({detector: anomalyDetector, openPeriods: []})
    );

    await waitFor(() => {
      expect(
        result.current.chartProps?.additionalSeries?.find(
          series => series.name === 'Upper Threshold'
        )
      ).toBeDefined();
    });

    const metricLineTimestamps = result.current.chartProps?.series[0]?.data.map(
      point => point.name
    );

    const upperBound = result.current.chartProps?.additionalSeries?.find(
      series => series.name === 'Upper Threshold'
    );

    expect(metricLineTimestamps).toHaveLength(2);

    expect(upperBound).toMatchObject({
      data: metricLineTimestamps?.map(timestamp => [timestamp, 20]),
    });
  });

  it('requests anomaly bounds through the end of the last bucket', async () => {
    const intervalSeconds = anomalyDetector.dataSources[0].queryObj.snubaQuery.timeWindow;

    const firstBucketStartSeconds = Date.parse('2026-09-22T17:00:00Z') / 1000;

    const lastBucketStartSeconds = firstBucketStartSeconds + intervalSeconds;

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: EventsStatsFixture({
        data: [
          [firstBucketStartSeconds, [{count: 10}]],
          [lastBucketStartSeconds, [{count: 10}]],
        ],
      }),
    });

    const anomalyDataRequest = MockApiClient.addMockResponse({
      url: `/organizations/org-slug/detectors/${anomalyDetector.id}/anomaly-data/`,
      body: {data: []},
    });

    renderHookWithProviders(() =>
      useMetricDetectorChart({detector: anomalyDetector, openPeriods: []})
    );

    await waitFor(() => {
      expect(anomalyDataRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: {
            start: firstBucketStartSeconds,
            end: lastBucketStartSeconds + intervalSeconds,
          },
        })
      );
    });
  });
});
