import {ThemeFixture} from 'sentry-fixture/theme';

import type {HeatMapSeries} from 'sentry/views/dashboards/widgets/common/types';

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

  it('returns only the heat map series', () => {
    expect(new HeatMap(heatMapSeries(5)).toSeries({theme})).toHaveLength(1);
  });
});
