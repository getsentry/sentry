import type {CustomSeriesRenderItemAPI, CustomSeriesRenderItemParams} from 'echarts';
import {ThemeFixture} from 'sentry-fixture/theme';

import {FocusArea} from './focusArea';

describe('FocusArea', () => {
  it('washes the bars of the stretch without widening either axis', () => {
    const [series] = new FocusArea(
      {start: 1_000, end: 3_000},
      {name: 'focus', dataType: 'integer', barInterval: 1_000}
    ).toSeries({theme: ThemeFixture()});

    expect(series).toMatchObject({data: [[1_000]], encode: {x: 0}});

    const item = series!.renderItem!(
      {
        dataIndex: 0,
        coordSys: {type: 'cartesian2d', x: 0, y: 10, width: 500, height: 200},
      } as unknown as CustomSeriesRenderItemParams,
      {
        coord: ([time]: number[]) => [(time ?? 0) / 10, 0],
      } as unknown as CustomSeriesRenderItemAPI
    );

    // Bars are 100px wide and centred on their start, so the stretch's two bars
    // run from 50px to 250px
    expect(item).toMatchObject({shape: {x: 50, y: 10, width: 200, height: 200}});
  });
});
