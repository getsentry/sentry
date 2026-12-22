import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {AnomalyType} from 'sentry/views/alerts/types';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

import {getAnomalyDataPoints, hasEnoughHistory, useAnomalies} from './useAnomalies';

const HOUR_MS = 60 * 60_000;
const WEEK_HOURS = 7 * 24;
const NOW = Math.floor(Date.now() / HOUR_MS) * HOUR_MS;

/**
 * A series of hourly buckets ending `hoursAgo` hours before now
 */
function series(values: Array<number | null>, hoursAgo: number, extra = {}) {
  const items: TimeSeriesItem[] = values.map((value, index) => ({
    timestamp: NOW - (hoursAgo + values.length - index) * HOUR_MS,
    value,
  }));
  return TimeSeriesFixture({yAxis: 'count()', values: items, ...extra});
}

function timestamps(points: Array<[number, unknown]>) {
  return points.map(([timestamp]) => (NOW - timestamp * 1000) / HOUR_MS);
}

describe('getAnomalyDataPoints', () => {
  it('drops history buckets that overlap the chart', () => {
    // History runs 6 to 2 hours ago, the chart 3 to 0 hours ago.
    const {historicalData, currentData} = getAnomalyDataPoints(
      series([1, 2, 3, 4], 2),
      series([5, 6, 7], 0)
    );
    expect(timestamps(historicalData)).toEqual([6, 5, 4]);
    expect(timestamps(currentData)).toEqual([3, 2, 1]);
  });

  it('drops incomplete buckets and buckets after now', () => {
    const chart = series([5, 6, 7], 0);
    chart.values[2] = {...chart.values[2]!, incomplete: true};
    chart.values.push({timestamp: NOW + HOUR_MS, value: 0});
    const {currentData} = getAnomalyDataPoints(undefined, chart);
    expect(currentData).toEqual([
      [(NOW - 3 * HOUR_MS) / 1000, {count: 5}],
      [(NOW - 2 * HOUR_MS) / 1000, {count: 6}],
    ]);
  });
});

describe('hasEnoughHistory', () => {
  it('needs 7 days of history before the chart', () => {
    const chart = getAnomalyDataPoints(undefined, series([5], 0)).currentData;
    const week = getAnomalyDataPoints(
      series(
        Array.from({length: WEEK_HOURS}, () => 1),
        1
      ),
      undefined
    );
    const day = getAnomalyDataPoints(
      series(
        Array.from({length: 24}, () => 1),
        1
      ),
      undefined
    );
    expect(hasEnoughHistory(week.historicalData, chart)).toBe(true);
    expect(hasEnoughHistory(day.historicalData, chart)).toBe(false);
    expect(hasEnoughHistory([], chart)).toBe(false);
  });
});

describe('useAnomalies', () => {
  const organization = OrganizationFixture();
  const anomalyWindow = {
    intervalMinutes: 60,
    historyRange: {start: '2026-10-15T12:00:00', end: '2026-10-30T13:00:00'},
  };
  const props = {
    chartTimeSeries: series([5, 6, 7], 0),
    dataset: DiscoverDatasets.SPANS,
    referrer: 'api.explore.spans-timeseries',
    request: {
      yAxis: 'count()',
      query: 'span.op:db',
      transformations: [['fill(zero)']],
      extrapolate: false,
    },
    window: anomalyWindow,
  };

  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [2]}));
    MockApiClient.clearMockResponses();
  });

  function mockHistory(values: Array<number | null>) {
    return MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: [series(values, 3)]},
    });
  }

  it("fetches history with the chart's request and sends it to Seer", async () => {
    const historyRequest = mockHistory(Array.from({length: WEEK_HOURS}, () => 1));
    const anomalies = [
      {
        timestamp: (NOW - 3 * HOUR_MS) / 1000,
        value: 5,
        anomaly: {anomaly_score: 1, anomaly_type: AnomalyType.HIGH_CONFIDENCE},
        yhat_lower: 1,
        yhat_upper: 2,
      },
    ];
    const seerRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/anomalies/',
      method: 'POST',
      body: anomalies,
    });

    const {result} = renderHookWithProviders(useAnomalies, {
      organization,
      initialProps: props,
    });

    await waitFor(() => expect(result.current.anomalies).toBeDefined());
    // Seer's buckets become a plottable, with the anomalous one as an area
    expect(result.current.anomalies?.anomalyTimeline.timeRanges).toEqual([
      expect.objectContaining({start: NOW - 3 * HOUR_MS, end: NOW - 2 * HOUR_MS}),
    ]);
    expect(result.current.anomalies?.getThresholdAt(NOW - 3 * HOUR_MS)).toBe(2);
    expect(historyRequest.mock.calls[0][1].query).toMatchObject({
      yAxis: 'count()',
      query: 'span.op:db',
      'transformations[0]': ['fill(zero)'],
      disableAggregateExtrapolation: '1',
      interval: '60m',
      start: '2026-10-15T12:00:00.000',
      end: '2026-10-30T13:00:00.000',
    });
    expect(seerRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events/anomalies/',
      expect.objectContaining({
        data: expect.objectContaining({
          project_id: '2',
          include_bounds: true,
          config: expect.objectContaining({direction: 'up', time_period: 60}),
          current_data: [
            [(NOW - 3 * HOUR_MS) / 1000, {count: 5}],
            [(NOW - 2 * HOUR_MS) / 1000, {count: 6}],
            [(NOW - HOUR_MS) / 1000, {count: 7}],
          ],
        }),
      })
    );
  });

  it('skips Seer when retention leaves under 7 days of history', async () => {
    // Older buckets come back marked outside retention, leaving a day of history
    const history = series(
      Array.from({length: WEEK_HOURS}, () => 1),
      3
    );
    history.values = history.values.map((item, index) =>
      index < WEEK_HOURS - 24
        ? {...item, incomplete: true, incompleteReason: 'OUTSIDE_RETENTION'}
        : item
    );
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: [history]},
    });
    const seerRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/anomalies/',
      method: 'POST',
      body: [],
    });

    const {result} = renderHookWithProviders(useAnomalies, {
      organization,
      initialProps: props,
    });

    await waitFor(() => expect(result.current.historyOutsideRetention).toBe(true));
    expect(result.current.anomalies).toBeUndefined();
    expect(seerRequest).not.toHaveBeenCalled();
  });
});
