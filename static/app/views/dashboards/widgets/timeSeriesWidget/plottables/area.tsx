import type {CustomSeriesOption, CustomSeriesRenderItem, LineSeriesOption} from 'echarts';

import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {defined} from 'sentry/utils/defined';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {segmentTimeSeriesByDisplayStyle} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import {
  hatchLinesDecal,
  markLineColor,
} from 'sentry/views/dashboards/widgets/timeSeriesWidget/lowConfidenceStripes';
import {LOW_CONFIDENCE_OPACITY} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';

import {
  ContinuousTimeSeries,
  DEFAULT_SEGMENT_BY,
  type ContinuousTimeSeriesPlottingOptions,
} from './continuousTimeSeries';
import type {Plottable} from './plottable';

/**
 * Stacked values by timestamp, in the plotted unit
 */
export type AreaStack = ReadonlyMap<number, number>;

type AreaPlottingOptions = ContinuousTimeSeriesPlottingOptions & {
  /**
   * The top of the areas stacked under this one on the same Y axis, from
   * `stackOn`. Low confidence stripes need it to find the area's bottom edge,
   * because they're drawn by a custom series that ECharts doesn't stack
   */
  stackedOn?: AreaStack;
};

export class Area extends ContinuousTimeSeries implements Plottable {
  /**
   * The top of the stack once this area is stacked on `stackedOn`, as ECharts
   * stacks it: by timestamp, with missing values as zero
   */
  stackOn(
    stackedOn: AreaStack,
    unit: ContinuousTimeSeriesPlottingOptions['unit']
  ): AreaStack {
    const stack = new Map(stackedOn);

    for (const {timestamp, value} of scaleTimeSeriesData(this.timeSeries, unit).values) {
      stack.set(timestamp, (stack.get(timestamp) ?? 0) + (value ?? 0));
    }

    return stack;
  }

  toSeries(
    plottingOptions: AreaPlottingOptions
  ): Array<LineSeriesOption | CustomSeriesOption> {
    const {config = {}} = this;
    const segmentBy = plottingOptions.segmentBy ?? DEFAULT_SEGMENT_BY;

    const color = plottingOptions.color ?? config.color ?? undefined;

    const plottableSeries: Array<LineSeriesOption | CustomSeriesOption> = [];

    const commonOptions = {
      name: this.name,
      color,
      animation: false,
      yAxisIndex: plottingOptions.yAxisPosition === 'left' ? 0 : 1,
      // Emphasis looks the same as normal, but it lifts the area's fill over the
      // low confidence stripes, which then disappear on hover
      emphasis: {disabled: true},
    };

    // ECharts groups stacks by name, even when series use different Y axes.
    const stackPrefix = plottingOptions.yAxisPosition;

    const segments = segmentTimeSeriesByDisplayStyle(this.timeSeries, {segmentBy});

    segments.forEach(([timeSeries, style], index) => {
      const data = scaleTimeSeriesData(timeSeries, plottingOptions.unit).values.map(
        item => this.toDataPoint(item, segmentBy)
      );

      if (style === 'incomplete') {
        plottableSeries.push(
          createLineSeries({
            ...commonOptions,
            stack: `incomplete-${stackPrefix}-${index}`,
            data,
            lineStyle: {type: 'dotted'},
            areaStyle: {color, opacity: 0.8},
            silent: true,
          })
        );
      }

      if (style === 'lowConfidence') {
        plottableSeries.push(
          createLineSeries({
            ...commonOptions,
            stack: `lowConfidence-${stackPrefix}-${index}`,
            data,
            lineStyle: {opacity: LOW_CONFIDENCE_OPACITY},
            areaStyle: {color, opacity: LOW_CONFIDENCE_OPACITY},
          })
        );
      }

      if (style === 'normal') {
        plottableSeries.push(
          createLineSeries({
            ...commonOptions,
            stack: `complete-${stackPrefix}-${index}`,
            areaStyle: {color, opacity: 1},
            data,
          })
        );
      }
    });

    const {lowConfidenceStripes} = plottingOptions;
    if (lowConfidenceStripes && color) {
      plottableSeries.push(
        this.lowConfidenceStripesSeries(plottingOptions, markLineColor(color))
      );
    }

    return plottableSeries;
  }

  /**
   * Stripes over the area's low confidence stretches, cut to the area's own
   * band of the stack, so the series stays one series rather than being split
   * into segments. The stretches' edges can fall between data points, so the
   * band's edges are interpolated there
   */
  private lowConfidenceStripesSeries(
    {unit, yAxisPosition, stackedOn = new Map()}: AreaPlottingOptions,
    stripeColor: string
  ): CustomSeriesOption {
    const points = scaleTimeSeriesData(this.timeSeries, unit).values.filter(
      item => item.value !== null
    );
    const timestamps = points.map(item => item.timestamp);
    const bottoms: Point[] = points.map(({timestamp}) => [
      timestamp,
      stackedOn.get(timestamp) ?? 0,
    ]);
    const tops: Point[] = points.map(({timestamp, value}) => [
      timestamp,
      (stackedOn.get(timestamp) ?? 0) + (value ?? 0),
    ]);

    const first = timestamps.at(0);
    const last = timestamps.at(-1);
    const ranges: TimeRange[] =
      defined(first) && defined(last)
        ? this.lowConfidenceRanges
            .map(({start, end}) => ({
              start: Math.max(start, first),
              end: Math.min(end, last),
            }))
            .filter(({start, end}) => start < end)
        : [];

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const range = ranges[params.dataIndex];
      if (!range) {
        return null;
      }

      const edges = [
        range.start,
        ...timestamps.filter(
          timestamp => timestamp > range.start && timestamp < range.end
        ),
        range.end,
      ];

      const topEdge = edges.map(x => api.coord([x, interpolate(tops, x)]));
      const bottomEdge = edges
        .map(x => api.coord([x, interpolate(bottoms, x)]))
        .reverse();

      return {
        type: 'polygon',
        silent: true,
        // Over the area's fill (0), under its line (10)
        z2: 5,
        shape: {points: [...topEdge, ...bottomEdge]},
        style: {
          // A decal only draws over a fill
          fill: 'transparent',
          decal: hatchLinesDecal(stripeColor),
        },
      };
    };

    return {
      id: `${this.name}${LOW_CONFIDENCE_STRIPES_SUFFIX}`,
      // The area's own name, so hiding the area from the legend hides its stripes
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: ranges.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem,
      // The same `z` as line series, so `z2` places the stripes between an
      // area's fill and its line
      z: 3,
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };
  }
}

type Point = [x: number, y: number];

/**
 * Linear interpolation of a line through `points` at `x`, clamped to its ends.
 * `points` must be sorted by `x`
 */
function interpolate(points: Point[], x: number): number {
  const afterIndex = points.findIndex(([pointX]) => pointX >= x);
  const after = points[afterIndex];
  const before = points[afterIndex - 1];

  if (!after) {
    return points.at(-1)?.[1] ?? 0;
  }

  if (!before || after[0] === x) {
    return after[1];
  }

  const [beforeX, beforeY] = before;
  const [afterX, afterY] = after;

  return beforeY + ((afterY - beforeY) * (x - beforeX)) / (afterX - beforeX);
}

const LOW_CONFIDENCE_STRIPES_SUFFIX = '__low_confidence_stripes';
