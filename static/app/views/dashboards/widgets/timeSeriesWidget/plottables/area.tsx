import type {CustomSeriesOption, CustomSeriesRenderItem, LineSeriesOption} from 'echarts';

import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {defined} from 'sentry/utils/defined';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {
  segmentTimeSeriesByDisplayStyle,
  type TimeSeriesDisplayStyle,
  type TimeSeriesSegmentField,
} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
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

type YAxisPosition = ContinuousTimeSeriesPlottingOptions['yAxisPosition'];

/**
 * Every timestamp of the areas on each Y axis, sorted. ECharts stacks areas on
 * the same Y axis by data index, so every area there plots these timestamps,
 * as `stackTimestamps`
 */
export function getAreaStackTimestamps(
  areas: readonly Area[],
  getYAxisPosition: (area: Area) => YAxisPosition
): Record<YAxisPosition, readonly number[]> {
  const timestamps = {left: new Set<number>(), right: new Set<number>()};
  for (const area of areas) {
    for (const {timestamp} of area.timeSeries.values) {
      timestamps[getYAxisPosition(area)].add(timestamp);
    }
  }

  return {
    left: [...timestamps.left].toSorted((a, b) => a - b),
    right: [...timestamps.right].toSorted((a, b) => a - b),
  };
}

type AreaPlottingOptions = ContinuousTimeSeriesPlottingOptions & {
  /**
   * Every timestamp of the areas stacked on the same Y axis. ECharts stacks
   * series by data index, so each area plots a value or a gap at every one of
   * them, which puts the same timestamp at the same index across the stack
   */
  stackTimestamps?: readonly number[];
  /**
   * The top of the areas stacked under this one on the same Y axis, from
   * `stackOn`. ECharts doesn't stack custom series, so the overlay that draws
   * the area needs it to find the area's bottom edge
   */
  stackedOn?: AreaStack;
};

/**
 * How the overlay draws each display style. Lines are 2px, like ECharts' line
 * series
 */
const STRETCH_STYLES: Record<
  TimeSeriesDisplayStyle,
  {fillOpacity: number; lineOpacity: number; lineDash?: 'dotted'}
> = {
  normal: {fillOpacity: 1, lineOpacity: 1},
  lowConfidence: {
    fillOpacity: LOW_CONFIDENCE_OPACITY,
    lineOpacity: LOW_CONFIDENCE_OPACITY,
  },
  incomplete: {fillOpacity: 0.8, lineOpacity: 1, lineDash: 'dotted'},
};

type OverlayPiece =
  | {end: number; kind: 'stretch'; start: number; style: TimeSeriesDisplayStyle}
  | {end: number; kind: 'stripes'; start: number};

export class Area extends ContinuousTimeSeries implements Plottable {
  /**
   * The top of the stack once this area is stacked on `stackedOn`, by
   * timestamp, with missing values as zero. That matches ECharts' stacking by
   * data index, because every area in a stack plots the same `stackTimestamps`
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

  /**
   * One line series per area, in one stack per Y axis, so the stack lines up
   * whatever the area's display styles are. Splitting an area into a series
   * per style would split it across stacks, and ECharts would draw some
   * stretches from zero. The line series draws nothing itself, and keeps the
   * stacking, the tooltip, the hover dots, and the Y axis range. A custom
   * series draws the area over it, styled stretch by stretch
   */
  toSeries(
    plottingOptions: AreaPlottingOptions
  ): Array<LineSeriesOption | CustomSeriesOption> {
    const {config = {}} = this;
    const segmentBy = plottingOptions.segmentBy ?? DEFAULT_SEGMENT_BY;
    const color = plottingOptions.color ?? config.color;
    const yAxisIndex = plottingOptions.yAxisPosition === 'left' ? 0 : 1;

    const items = scaleTimeSeriesData(this.timeSeries, plottingOptions.unit).values;
    const itemsByTimestamp = new Map(items.map(item => [item.timestamp, item]));
    const timestamps =
      plottingOptions.stackTimestamps ?? items.map(item => item.timestamp);

    return [
      createLineSeries({
        name: this.name,
        color,
        animation: false,
        yAxisIndex,
        // ECharts groups stacks by name, even when series use different Y axes
        stack: `area-${plottingOptions.yAxisPosition}`,
        data: timestamps.map(timestamp =>
          this.toDataPoint(
            itemsByTimestamp.get(timestamp) ?? {timestamp, value: null},
            segmentBy
          )
        ),
        lineStyle: {width: 0},
        // The series draws nothing, so there is nothing to emphasize
        emphasis: {disabled: true},
      }),
      this.overlaySeries({...plottingOptions, segmentBy}, color),
    ];
  }

  /**
   * Draws the area in its own band of the stack: the fill and line of each
   * display style stretch, and stripes over low confidence stretches. Fills and
   * lines follow the data points, and break where values are missing, like a
   * line series. Low confidence stretches' edges can fall between data points,
   * so the stripes' edges are interpolated there
   */
  private overlaySeries(
    {
      unit,
      yAxisPosition,
      segmentBy,
      lowConfidenceStripes,
      stackedOn = new Map(),
    }: AreaPlottingOptions & {segmentBy: readonly TimeSeriesSegmentField[]},
    color: string
  ): CustomSeriesOption {
    const items = scaleTimeSeriesData(this.timeSeries, unit).values;
    const bottom = (timestamp: number) => stackedOn.get(timestamp) ?? 0;
    const top = ({timestamp, value}: TimeSeriesItem) => bottom(timestamp) + (value ?? 0);

    const points = items.filter(item => item.value !== null);
    const timestamps = points.map(item => item.timestamp);
    const bottoms: Point[] = timestamps.map(timestamp => [timestamp, bottom(timestamp)]);
    const tops: Point[] = points.map(item => [item.timestamp, top(item)]);

    const stretches: OverlayPiece[] = segmentTimeSeriesByDisplayStyle(
      {...this.timeSeries, values: items},
      {segmentBy}
    ).flatMap(([{values}, style]) => {
      const start = values.at(0)?.timestamp;
      const end = values.at(-1)?.timestamp;
      return defined(start) && defined(end)
        ? [{kind: 'stretch' as const, style, start, end}]
        : [];
    });

    const first = timestamps.at(0);
    const last = timestamps.at(-1);
    const stripes: OverlayPiece[] =
      lowConfidenceStripes && defined(first) && defined(last)
        ? this.lowConfidenceRanges
            .map(({start, end}) => ({
              kind: 'stripes' as const,
              start: Math.max(start, first),
              end: Math.min(end, last),
            }))
            .filter(({start, end}) => start < end)
        : [];

    const pieces = [...stretches, ...stripes];
    const stripeColor = markLineColor(color);

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const piece = pieces[params.dataIndex];
      if (!piece) {
        return null;
      }

      if (piece.kind === 'stripes') {
        const edges = [
          piece.start,
          ...timestamps.filter(
            timestamp => timestamp > piece.start && timestamp < piece.end
          ),
          piece.end,
        ];

        return {
          type: 'polygon',
          silent: true,
          // Over the areas' fills (0), under their lines (10)
          z2: 5,
          shape: {
            points: [
              ...edges.map(x => api.coord([x, interpolate(tops, x)])),
              ...edges.map(x => api.coord([x, interpolate(bottoms, x)])).reverse(),
            ],
          },
          style: {
            // A decal only draws over a fill
            fill: 'transparent',
            decal: hatchLinesDecal(stripeColor),
          },
        };
      }

      const {fillOpacity, lineOpacity, lineDash} = STRETCH_STYLES[piece.style];
      const runs = splitAtGaps(
        items.filter(item => item.timestamp >= piece.start && item.timestamp <= piece.end)
      ).filter(run => run.length > 1);

      return {
        type: 'group',
        children: runs.flatMap(run => {
          const topEdge = run.map(item => api.coord([item.timestamp, top(item)]));
          const bottomEdge = run
            .map(item => api.coord([item.timestamp, bottom(item.timestamp)]))
            .reverse();

          return [
            {
              type: 'polygon' as const,
              silent: true,
              z2: 0,
              shape: {points: [...topEdge, ...bottomEdge]},
              style: {fill: color, opacity: fillOpacity},
            },
            {
              type: 'polyline' as const,
              silent: true,
              z2: 10,
              shape: {points: topEdge},
              style: {
                fill: 'none',
                stroke: color,
                lineWidth: 2,
                lineJoin: 'bevel' as const,
                lineDash,
                opacity: lineOpacity,
              },
            },
          ];
        }),
      };
    };

    return {
      id: `${this.name}${OVERLAY_SUFFIX}`,
      // The area's own name, so hiding the area from the legend hides its overlay
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: pieces.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem,
      // The same `z` as line series, so `z2` orders every area's fills, stripes,
      // and lines
      z: 3,
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };
  }
}

/**
 * Splits items into runs of present values, like a line series breaks at
 * missing values
 */
function splitAtGaps(items: readonly TimeSeriesItem[]): TimeSeriesItem[][] {
  const runs: TimeSeriesItem[][] = [];
  let run: TimeSeriesItem[] = [];

  for (const item of items) {
    if (item.value === null) {
      runs.push(run);
      run = [];
    } else {
      run.push(item);
    }
  }

  return [...runs, run];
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

const OVERLAY_SUFFIX = '__overlay';
