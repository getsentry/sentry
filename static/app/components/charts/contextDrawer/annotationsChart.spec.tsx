import type {AnnotationItem} from 'sentry/components/charts/annotations/types';

import {annotationsToSeries} from './annotationsChart';

function annotation(category: AnnotationItem['category'], start: number): AnnotationItem {
  return {
    id: `${category}:${start}`,
    kind: 'timeseriesAnnotation',
    category,
    start,
    title: '',
  };
}

describe('annotationsToSeries', () => {
  it('returns an empty object for no annotations', () => {
    expect(annotationsToSeries([], 60_000)).toEqual({});
  });

  it('counts each category per bucket, zerofilled between the first and last bucket', () => {
    const series = annotationsToSeries(
      [
        annotation('release', 0),
        annotation('release', 59_999),
        annotation('release', 180_000),
        annotation('feature_flag_change', 60_000),
      ],
      60_000
    );

    expect(series.release).toEqual({
      yAxis: 'Release',
      meta: {valueType: 'integer', valueUnit: null, interval: 60_000},
      values: [
        {timestamp: 0, value: 2},
        {timestamp: 60_000, value: 0},
        {timestamp: 120_000, value: 0},
        {timestamp: 180_000, value: 1},
      ],
    });
    expect(series.feature_flag_change!.values).toEqual([
      {timestamp: 0, value: 0},
      {timestamp: 60_000, value: 1},
      {timestamp: 120_000, value: 0},
      {timestamp: 180_000, value: 0},
    ]);
  });
});
