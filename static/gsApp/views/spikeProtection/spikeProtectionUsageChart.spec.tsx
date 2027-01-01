import {ThemeFixture} from 'sentry-fixture/theme';

import {render} from 'sentry-test/reactTestingLibrary';

import {DATA_CATEGORY_INFO} from 'sentry/constants';
import {DataCategory, DataCategoryExact} from 'sentry/types/core';
import {ChartDataTransform, UsageChart} from 'sentry/views/organizationStats/usageChart';

import {SpikeProtectionUsageChart} from 'getsentry/views/spikeProtection/spikeProtectionUsageChart';
import type {SpikeDetails, SpikeThresholds} from 'getsentry/views/spikeProtection/types';

// echarts does not render in jsdom, so assert on the series handed to UsageChart
jest.mock('sentry/views/organizationStats/usageChart', () => ({
  ...jest.requireActual('sentry/views/organizationStats/usageChart'),
  UsageChart: jest.fn(() => null),
}));

const theme = ThemeFixture();
const errorInfo = DATA_CATEGORY_INFO[DataCategoryExact.ERROR];
const transactionInfo = DATA_CATEGORY_INFO[DataCategoryExact.TRANSACTION];

const spikeThresholds: SpikeThresholds = {
  start: '2024-01-01T00:00:00Z',
  end: '2024-01-04T00:00:00Z',
  intervals: [
    '2024-01-01T00:00:00Z',
    '2024-01-02T00:00:00Z',
    '2024-01-03T00:00:00Z',
    '2024-01-04T00:00:00Z',
  ],
  groups: [{billing_metric: errorInfo.uid, threshold: [100, 0, 300, 400]}],
};

const storedSpikes: SpikeDetails[] = [
  {
    dataCategory: errorInfo.name,
    start: '2024-01-02T06:00:00Z',
    end: '2024-01-02T18:00:00Z',
    threshold: 100,
    dropped: 10,
  },
  {
    dataCategory: errorInfo.name,
    start: '2024-01-03T06:00:00Z',
    threshold: 300,
    dropped: 5,
  },
  {
    dataCategory: transactionInfo.name,
    start: '2024-01-01T00:00:00Z',
    end: '2024-01-02T00:00:00Z',
    threshold: 50,
    dropped: 1,
  },
];

function getChartSeries() {
  const mockUsageChart = jest.mocked(UsageChart);
  return mockUsageChart.mock.lastCall![0].chartSeries as any[];
}

function ExampleSpikeProtectionUsageChart({
  dataTransform,
}: {
  dataTransform: ChartDataTransform;
}) {
  return (
    <SpikeProtectionUsageChart
      dataCategory={DataCategory.ERRORS}
      dataCategoryInfo={errorInfo}
      dataTransform={dataTransform}
      isLoading={false}
      spikeThresholds={spikeThresholds}
      storedSpikes={storedSpikes}
      usageDateStart="2024-01-01T00:00:00Z"
      usageDateEnd="2024-01-04T00:00:00Z"
      usageDateInterval="1d"
      usageDateShowUtc
      usageStats={{accepted: [], projected: []}}
    />
  );
}

describe('SpikeProtectionUsageChart', () => {
  beforeEach(() => {
    jest.mocked(UsageChart).mockClear();
  });

  it('adds threshold and spike region series for periodic data', () => {
    render(
      <ExampleSpikeProtectionUsageChart dataTransform={ChartDataTransform.PERIODIC} />
    );

    expect(UsageChart).toHaveBeenCalledWith(
      expect.objectContaining({
        dataCategory: DataCategory.ERRORS,
        isLoading: false,
        storedSpikes,
      }),
      undefined
    );

    const [thresholdSeries, regionSeries] = getChartSeries();
    expect(getChartSeries()).toHaveLength(2);

    expect(thresholdSeries).toEqual(
      expect.objectContaining({
        name: 'Spike Protection Threshold',
        color: theme.colors.gray400,
        lineStyle: {type: 'dotted'},
        tooltip: {show: false},
        data: [
          {value: ['Jan 1', 100]},
          {value: ['Jan 2', '--']},
          {value: ['Jan 3', 300]},
          {value: ['Jan 4', 400]},
        ],
      })
    );

    // Spikes snap outward to whole intervals, the transaction spike is dropped, and the
    // ongoing spike runs to the end of the chart
    expect(regionSeries).toEqual(
      expect.objectContaining({
        name: 'Spikes',
        itemStyle: {
          color: theme.colors.red100,
          borderColor: theme.colors.red400,
          borderWidth: 0.1,
        },
        markArea: expect.objectContaining({
          emphasis: {itemStyle: {color: theme.colors.red400}},
          itemStyle: {color: theme.colors.red200, opacity: 0.2},
          data: [
            [{xAxis: 'Jan 2'}, {xAxis: 'Jan 3'}],
            [{xAxis: 'Jan 3'}, {xAxis: 'Jan 4'}],
          ],
        }),
        markLine: expect.objectContaining({
          itemStyle: {color: theme.colors.red200},
          data: [{xAxis: 'Jan 2'}, {xAxis: 'Jan 3'}],
        }),
      })
    );
  });

  it('adds no spike series for cumulative data', () => {
    render(
      <ExampleSpikeProtectionUsageChart dataTransform={ChartDataTransform.CUMULATIVE} />
    );

    expect(getChartSeries()).toEqual([]);
  });
});
