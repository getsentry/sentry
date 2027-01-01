import type {
  CustomSeriesOption,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
} from 'echarts';
import {ThemeFixture} from 'sentry-fixture/theme';

import type {HeatMapSeries} from 'sentry/views/dashboards/widgets/common/types';
import {LOW_CONFIDENCE_CELLS_NAME} from 'sentry/views/dashboards/widgets/heatMapWidget/settings';
import {markLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/markLineColor';

import {HeatMap} from './heatMap';

const HOUR = 60 * 60 * 1000;

function heatMapSeries(bucketCount: number): HeatMapSeries {
  return {
    meta: {
      xAxis: {
        name: 'time',
        start: 0,
        end: bucketCount * HOUR,
        bucketCount,
        bucketSize: 3600,
      },
      yAxis: {
        name: 'value',
        start: 0,
        end: 100,
        bucketCount: 2,
        bucketSize: 50,
        valueType: 'duration',
        valueUnit: null,
      },
      zAxis: {name: 'count()', start: 0, end: 4},
    },
    values: [
      {xAxis: 0, yAxis: 0, zAxis: 4},
      {xAxis: HOUR, yAxis: 0, zAxis: 2, confidence: 'low'},
      {xAxis: HOUR, yAxis: 50, zAxis: 0, confidence: 'low'},
      {xAxis: 2 * HOUR, yAxis: 0, zAxis: 1, confidence: 'low'},
      {xAxis: 4 * HOUR, yAxis: 50, zAxis: null, confidence: 'low'},
    ],
  };
}

describe('HeatMap', () => {
  const theme = ThemeFixture();

  it.each([
    {confidences: [undefined, null], expected: 'full'},
    {confidences: ['high', null], expected: 'high'},
    {confidences: ['high', 'low'], expected: 'mixed'},
    {confidences: ['low', null], expected: 'mixed'},
    {confidences: ['low', 'low'], expected: 'low'},
  ] as const)(
    'has $expected confidence when its cells have $confidences',
    ({confidences, expected}) => {
      const heatMap = new HeatMap({
        ...heatMapSeries(2),
        values: confidences.map((confidence, i) => ({
          xAxis: i * HOUR,
          yAxis: 0,
          zAxis: 1,
          confidence,
        })),
      });

      expect(heatMap.confidence).toBe(expected);
    }
  );

  function lowConfidenceCells(heatMap: HeatMap) {
    return heatMap
      .toSeries({theme, showConfidence: true})
      .find(({id}) => id === LOW_CONFIDENCE_CELLS_NAME) as CustomSeriesOption | undefined;
  }

  function renderItem(series: CustomSeriesOption | undefined, colorPosition: number) {
    const values = [0, 0, colorPosition];
    const visuals: Record<string, string> = {color: '#7553ff'};
    return series!.renderItem!(
      {dataIndex: 0} as unknown as CustomSeriesRenderItemParams,
      {
        value: (dimension: number) => values[dimension],
        coord: () => [100, 50],
        size: () => [10, 20],
        visual: (visualType: string) => visuals[visualType],
      } as unknown as CustomSeriesRenderItemAPI
    );
  }

  it('merges touching low confidence buckets into ranges', () => {
    expect(new HeatMap(heatMapSeries(5)).lowConfidenceRanges).toEqual([
      {start: HOUR, end: 3 * HOUR},
      {start: 4 * HOUR, end: 5 * HOUR},
    ]);
  });

  it('marks only colored low confidence cells', () => {
    const series = lowConfidenceCells(new HeatMap(heatMapSeries(5)));

    expect(series?.data).toEqual([
      [HOUR, 0, 2 / 3],
      [2 * HOUR, 0, 1 / 3],
    ]);
  });

  it('leaves the cells alone without showConfidence', () => {
    expect(new HeatMap(heatMapSeries(5)).toSeries({theme})).toHaveLength(1);
  });

  it('stripes low confidence cells in a shade of their color', () => {
    expect(renderItem(lowConfidenceCells(new HeatMap(heatMapSeries(5))), 1)).toEqual(
      expect.objectContaining({
        type: 'rect',
        shape: {x: 94.75, y: 39.75, width: 10.5, height: 20.5},
        style: {
          fill: 'transparent',
          decal: expect.objectContaining({
            dashArrayY: [1, 5],
            color: markLineColor('#7553ff'),
          }),
        },
      })
    );
  });
});
