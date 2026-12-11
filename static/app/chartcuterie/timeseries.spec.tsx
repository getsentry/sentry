import type {
  CustomSeriesOption,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
  SeriesOption,
} from 'echarts';
import {ThemeFixture} from 'sentry-fixture/theme';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {DisplayType} from 'sentry/views/dashboards/types';

import {makeTimeseriesCharts} from './timeseries';

describe('makeTimeseriesCharts', () => {
  it('draws stacked areas on the areas under them', () => {
    const [descriptor] = makeTimeseriesCharts(ThemeFixture());
    const timeSeries = [10, 20].map((value, order) =>
      TimeSeriesFixture({
        groupBy: [{key: 'span.op', value: `op-${order}`}],
        meta: {...TimeSeriesFixture().meta, order},
        values: [
          {timestamp: 0, value},
          {timestamp: 100, value},
        ],
      })
    );

    const {series} = descriptor!.getOption({timeSeries, type: DisplayType.AREA}) as {
      series: SeriesOption[];
    };
    const overlays = series.filter(
      (item): item is CustomSeriesOption => item.type === 'custom'
    );

    const {children} = overlays[1]!.renderItem!(
      {dataIndex: 0} as unknown as CustomSeriesRenderItemParams,
      {coord: (point: number[]) => point} as unknown as CustomSeriesRenderItemAPI
    ) as any;

    expect(children[0].shape.points).toEqual([
      [0, 30],
      [100, 30],
      [100, 10],
      [0, 10],
    ]);
  });
});
