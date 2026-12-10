import type {CustomSeriesOption, LineSeriesOption} from 'echarts';

import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {
  segmentTimeSeriesByDisplayStyle,
  type TimeSeriesDisplayStyle,
} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import {LOW_CONFIDENCE_OPACITY} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';

import {
  ContinuousTimeSeries,
  DEFAULT_SEGMENT_BY,
  type ContinuousTimeSeriesPlottingOptions,
} from './continuousTimeSeries';
import type {Plottable} from './plottable';

export class Line extends ContinuousTimeSeries implements Plottable {
  toSeries(
    plottingOptions: ContinuousTimeSeriesPlottingOptions
  ): Array<LineSeriesOption | CustomSeriesOption> {
    const {config = {}} = this;
    const segmentBy = plottingOptions.segmentBy ?? DEFAULT_SEGMENT_BY;

    const color = plottingOptions.color ?? config.color ?? undefined;

    const commonOptions: LineSeriesOption = {
      name: this.name,
      color,
      animation: false,
      yAxisIndex: plottingOptions.yAxisPosition === 'left' ? 0 : 1,
    };

    const segments = segmentTimeSeriesByDisplayStyle(this.timeSeries, {segmentBy});

    const lineSeries = segments.map(([timeSeries, style]) =>
      createLineSeries({
        ...commonOptions,
        ...STYLE_OPTIONS[style],
        data: scaleTimeSeriesData(timeSeries, plottingOptions.unit).values.map(item =>
          this.toDataPoint(item, segmentBy)
        ),
      })
    );

    if (!plottingOptions.lowConfidenceStripes || !color) {
      return lineSeries;
    }

    // The line stays solid, so crossing lines stay easy to follow. Lines in its
    // own color under its low confidence stretches mark them instead
    return [...lineSeries, this.lowConfidenceStripesSeries(plottingOptions, color)];
  }
}

const STYLE_OPTIONS: Record<TimeSeriesDisplayStyle, Partial<LineSeriesOption>> = {
  normal: {},
  lowConfidence: {lineStyle: {opacity: LOW_CONFIDENCE_OPACITY}},
  incomplete: {lineStyle: {type: 'dotted'}, silent: true},
};
