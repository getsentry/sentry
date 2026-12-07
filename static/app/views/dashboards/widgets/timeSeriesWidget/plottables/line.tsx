// eslint-disable-next-line no-restricted-imports
import color from 'color';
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

    const lineColor = plottingOptions.color ?? config.color ?? undefined;

    const commonOptions: LineSeriesOption = {
      name: this.name,
      color: lineColor,
      animation: false,
      yAxisIndex: plottingOptions.yAxisPosition === 'left' ? 0 : 1,
    };

    const styleOptions: Record<TimeSeriesDisplayStyle, Partial<LineSeriesOption>> = {
      normal: {},
      lowConfidence: lowConfidenceStyle(lineColor, plottingOptions.backgroundColor),
      incomplete: {lineStyle: {type: 'dotted'}, silent: true},
    };

    const segments = segmentTimeSeriesByDisplayStyle(this.timeSeries, {segmentBy});

    const lineSeries = segments.map(([timeSeries, style]) =>
      createLineSeries({
        ...commonOptions,
        ...styleOptions[style],
        data: scaleTimeSeriesData(timeSeries, plottingOptions.unit).values.map(item =>
          this.toDataPoint(item, segmentBy)
        ),
      })
    );

    if (!plottingOptions.lowConfidenceStripes || !lineColor) {
      return lineSeries;
    }

    // The line stays solid, so crossing lines stay easy to follow. Lines in its
    // own color under its low confidence stretches mark them instead
    return [...lineSeries, this.lowConfidenceStripesSeries(plottingOptions, lineColor)];
  }
}

// A translucent line lets the hatch under the data show through, so it reads
// as a hatch drawn over the line. Blending into the background looks the same
// over empty space, but keeps the line opaque
function lowConfidenceStyle(
  lineColor: string | undefined,
  backgroundColor: string | undefined
): Partial<LineSeriesOption> {
  if (!lineColor || !backgroundColor) {
    return {lineStyle: {opacity: LOW_CONFIDENCE_OPACITY}};
  }

  const fadedColor = color(backgroundColor)
    .mix(color(lineColor), LOW_CONFIDENCE_OPACITY)
    .hex();

  return {
    lineStyle: {color: fadedColor},
    // Hover would otherwise redraw the stretch in the full line color
    emphasis: {lineStyle: {color: fadedColor}},
  };
}
