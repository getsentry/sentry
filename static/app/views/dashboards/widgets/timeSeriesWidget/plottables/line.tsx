// eslint-disable-next-line no-restricted-imports
import color from 'color';
import type {CustomSeriesOption, LineSeriesOption} from 'echarts';

import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {
  segmentTimeSeriesByDisplayStyle,
  type TimeSeriesDisplayStyle,
} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import {lowConfidenceLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/lowConfidenceStripes';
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

    const {lowConfidenceStretches, textColor} = plottingOptions;
    if (!lowConfidenceStretches || !lineColor || !textColor) {
      return lineSeries;
    }

    // The line stays solid, so crossing lines stay easy to follow. It's drawn
    // again over its low confidence stretches, thicker and darker, to mark them
    const stretchColor = lowConfidenceLineColor(lineColor, textColor);

    return [
      ...lineSeries,
      this.lowConfidenceSeries(
        LOW_CONFIDENCE_STRETCHES_SUFFIX,
        plottingOptions.yAxisPosition,
        this.lowConfidenceStretches(plottingOptions.unit),
        ({top}, api) => ({
          type: 'polyline',
          silent: true,
          // Over the line (10)
          z2: 11,
          shape: {points: top.map(point => api.coord(point))},
          style: {
            fill: 'none',
            stroke: stretchColor,
            lineWidth: LOW_CONFIDENCE_LINE_WIDTH,
            lineJoin: 'round',
          },
        })
      ),
    ];
  }
}

/**
 * Half a pixel over ECharts' 2px line, enough to stand out without hiding the
 * lines under it
 */
const LOW_CONFIDENCE_LINE_WIDTH = 2.5;

const LOW_CONFIDENCE_STRETCHES_SUFFIX = '__low_confidence_stretches';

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
