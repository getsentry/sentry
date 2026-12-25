import {act, render, screen} from 'sentry-test/reactTestingLibrary';

import {BaseChart} from 'sentry/components/charts/baseChart';
import {DataCategory} from 'sentry/types/core';
import type {EChartDataZoomHandler} from 'sentry/types/echarts';

import {ChartDataTransform, UsageChart} from '.';

jest.mock('sentry/components/charts/baseChart', () => ({
  BaseChart: jest.fn().mockImplementation(() => <div data-test-id="base-chart" />),
}));

const chartProps = {
  dataCategory: DataCategory.ERRORS,
  dataTransform: ChartDataTransform.PERIODIC,
  usageDateStart: '2018-07-01T00:00:00Z',
  usageDateEnd: '2018-07-10T00:00:00Z',
  usageDateInterval: '1d',
  usageStats: {accepted: [], projected: []},
};

function getLastChartProps() {
  return jest.mocked(BaseChart).mock.lastCall![0];
}

describe('UsageChart', () => {
  beforeEach(() => {
    jest.mocked(BaseChart).mockClear();
  });

  it('sets the page date range from the selected bars', async () => {
    const {router} = render(<UsageChart {...chartProps} enableZoom />, {
      initialRouterConfig: {
        location: {pathname: '/settings/stats/', query: {statsPeriod: '14d'}},
      },
    });
    expect(await screen.findByTestId('base-chart')).toBeInTheDocument();

    const onDataZoom = getLastChartProps().onDataZoom!;
    act(() => {
      onDataZoom(
        {
          type: 'datazoom',
          start: 0,
          end: 100,
          batch: [{startValue: 2, endValue: 4}],
        } as Parameters<EChartDataZoomHandler>[0],
        {} as Parameters<EChartDataZoomHandler>[1]
      );
    });

    expect(router.location.query).toEqual(
      expect.objectContaining({start: '2018-07-03T00:00:00', end: '2018-07-06T00:00:00'})
    );
    expect(router.location.query.statsPeriod).toBeUndefined();
  });

  it('does not add zoom props without enableZoom', async () => {
    render(<UsageChart {...chartProps} />);
    expect(await screen.findByTestId('base-chart')).toBeInTheDocument();

    expect(getLastChartProps().onDataZoom).toBeUndefined();
    expect(getLastChartProps().toolBox).toBeUndefined();
  });
});
