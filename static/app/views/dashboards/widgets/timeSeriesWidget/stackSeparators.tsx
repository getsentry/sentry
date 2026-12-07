import type {CustomSeriesOption, CustomSeriesRenderItem} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {isMarkedLowConfidence} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/continuousTimeSeries';

/**
 * Width of the separation between stacked values, in pixels. A line of the
 * background between neighbors means they never stand apart by their colors
 * alone
 */
const SEPARATION = 1;

/**
 * ECharts' default gap between bars side by side, a share of a bar's width
 */
const BAR_GAP = 0.2;

/**
 * ECharts' narrowest bar on a time axis, in pixels
 */
const BAR_MIN_WIDTH = 1;

/**
 * ECharts' default line width, which areas draw along their tops
 */
const AREA_LINE_WIDTH = 2;

/**
 * Height of the solid line along the top of a tinted low confidence bar, as
 * wide as an area's line
 */
const TOP_LINE_WIDTH = AREA_LINE_WIDTH;

type Point = [x: number, y: number];

type StackedValues = readonly TimeSeriesItem[];

export type BarStack = {
  /**
   * Values of each series in the stack, in the plotted unit, bottom to top
   */
  layers: StackedValues[];
  yAxisIndex: number;
  /**
   * Color of each series in the stack, bottom to top, for the solid line along
   * the top of its low confidence bars
   */
  colors?: ReadonlyArray<string | undefined>;
};

export type AreaLayer = {
  /**
   * Top of the layers under this one, by timestamp
   */
  floor: ReadonlyMap<number, number>;
  /**
   * Values of the layer, in the plotted unit
   */
  values: StackedValues;
};

type BarSegment = {
  floor: number;
  item: TimeSeriesItem;
  /**
   * Place of the segment's stack among the stacks side by side
   */
  slot: number;
  timestamp: number;
  top: number;
  yAxisIndex: number;
  color: string | undefined;
};

type RenderItemParams = Parameters<CustomSeriesRenderItem>[0];
type RenderItemApi = Parameters<CustomSeriesRenderItem>[1];

/**
 * Every bar segment with a value, its floor the top of the segments under it
 */
function barSegments(stacks: readonly BarStack[]): BarSegment[] {
  return stacks.flatMap(({layers, yAxisIndex, colors}, slot) => {
    const floors = new Map<number, number>();

    return layers.flatMap((values, layer) =>
      values.flatMap(item => {
        const {timestamp, value} = item;

        // ECharts stacks negative values down from the axis on their own, and
        // empty values draw nothing
        if (value === null || value <= 0) {
          return [];
        }

        const floor = floors.get(timestamp) ?? 0;
        floors.set(timestamp, floor + value);

        return [
          {
            floor,
            item,
            slot,
            timestamp,
            top: floor + value,
            yAxisIndex,
            color: colors?.[layer],
          },
        ];
      })
    );
  });
}

/**
 * Where ECharts draws a stack's bar at a timestamp, as it lays out the stacks
 * side by side on a time axis
 */
function barLayout(stacks: readonly BarStack[]) {
  const timestamps = [
    ...new Set(
      stacks.flatMap(({layers}) =>
        layers.flatMap(values => values.map(({timestamp}) => timestamp))
      )
    ),
  ].toSorted((a, b) => a - b);
  const minimumGap = Math.min(
    ...timestamps.slice(1).map((timestamp, index) => timestamp - timestamps[index]!)
  );

  const slots = stacks.length;
  // ECharts' default space between columns of bars, a share of the space each
  // column has, narrower the more stacks share it
  const columnGap = Math.max(0.35 - slots * 0.04, 0.15);

  return (
    params: RenderItemParams,
    api: RenderItemApi,
    timestamp: number,
    slot: number
  ) => {
    const [center = 0] = api.coord([timestamp, 0]);

    // The space each column of bars has, as ECharts finds it on a time axis:
    // the narrowest step between timestamps, or the whole plot for one
    const band = Number.isFinite(minimumGap)
      ? Math.abs((api.coord([timestamp + minimumGap, 0])[0] ?? 0) - center)
      : (params.coordSys as CartesianCoordSys).width;
    const width = Math.max(
      BAR_MIN_WIDTH,
      (band * (1 - columnGap)) / (slots + (slots - 1) * BAR_GAP)
    );
    const left =
      center -
      (width * (slots + (slots - 1) * BAR_GAP)) / 2 +
      slot * width * (1 + BAR_GAP);

    return {left, width};
  };
}

/**
 * A rect across each of `segments`' bars, from `rectOf`, which gets the
 * segment's floor and top in pixels
 */
function barSegmentsSeries(
  name: string,
  stacks: readonly BarStack[],
  segments: readonly BarSegment[],
  rectOf: (
    segment: BarSegment,
    floor: number,
    top: number
  ) => {fill: string; height: number; y: number}
): CustomSeriesOption[] {
  const layout = barLayout(stacks);

  return [0, 1].flatMap(yAxisIndex => {
    const onAxis = segments.filter(segment => segment.yAxisIndex === yAxisIndex);
    if (onAxis.length === 0) {
      return [];
    }

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const segment = onAxis[params.dataIndex];
      if (!segment) {
        return null;
      }

      const [, floor = 0] = api.coord([segment.timestamp, segment.floor]);
      const [, top = 0] = api.coord([segment.timestamp, segment.top]);
      const {left, width} = layout(params, api, segment.timestamp, segment.slot);
      const {fill, height, y} = rectOf(segment, floor, top);

      return {
        type: 'rect',
        silent: true,
        // Over bars (1), even when hover lifts them (11)
        z2: 100,
        shape: {x: left, y, width, height},
        style: {fill},
      };
    };

    return [
      {
        id: `${STACK_SEPARATORS_PREFIX}${name}-${yAxisIndex}`,
        name: `${STACK_SEPARATORS_PREFIX}${name}-${yAxisIndex}`,
        type: 'custom',
        yAxisIndex,
        data: onAxis.map(({timestamp}) => [timestamp]),
        // Mapping only `x` keeps the values out of the Y axis extent
        encode: {x: 0},
        renderItem,
        // The same `z` as bar series, drawn after them, and under line and
        // area series (3)
        z: 2,
        clip: true,
        silent: true,
        animation: false,
        legendHoverLink: false,
        tooltip: {show: false},
      },
    ];
  });
}

/**
 * A line of `color` across each stacked bar where one segment meets the next,
 * along the bottom of the upper one. `stacks` are the stacks side by side at
 * each timestamp, in the order ECharts lays them out, with their series bottom
 * to top
 */
export function barSeparatorsSeries(
  stacks: readonly BarStack[],
  color: string
): CustomSeriesOption[] {
  const segments = barSegments(stacks).filter(({floor}) => floor > 0);

  return barSegmentsSeries('bars', stacks, segments, (_segment, floor, top) => {
    const height = Math.min(SEPARATION, floor - top);
    return {fill: color, height, y: floor - height};
  });
}

/**
 * A solid line of each low confidence bar's color along its top, inside it, so
 * a bar drawn in a lighter tint still shows its value in its own color. Only
 * series with a color in their stack's `colors` get one
 */
export function barTopsSeries(stacks: readonly BarStack[]): CustomSeriesOption[] {
  const segments = barSegments(stacks).filter(
    ({color, item}) => defined(color) && isMarkedLowConfidence(item)
  );

  return barSegmentsSeries('bar-tops', stacks, segments, ({color}, floor, top) => ({
    fill: color!,
    height: Math.min(TOP_LINE_WIDTH, floor - top),
    y: top,
  }));
}

/**
 * A line of `color` along each stacked area's boundary with the layers over
 * it, just over the lower layer's line, so the line draws over the rest of
 * it. `layers` are the areas on one Y axis, bottom to top, and `ceiling` is
 * the top of the stack
 */
export function areaSeparatorsSeries(
  layers: readonly AreaLayer[],
  ceiling: ReadonlyMap<number, number>,
  yAxisIndex: number,
  color: string
): CustomSeriesOption[] {
  // Runs of the boundary along each layer's floor, where there's a layer under it
  const runs = layers.flatMap(({floor, values}) => {
    const points: Point[] = values
      .filter(({value}) => value !== null)
      .map(({timestamp}) => [timestamp, floor.get(timestamp) ?? 0]);

    const layerRuns: Point[][] = [];
    let run: Point[] = [];

    points.forEach((point, index) => {
      const next = points[index + 1];

      if (next && (point[1] > 0 || next[1] > 0)) {
        run.push(...(run.length === 0 ? [point, next] : [next]));
      } else if (run.length > 0) {
        layerRuns.push(run);
        run = [];
      }
    });

    return layerRuns;
  });

  if (runs.length === 0) {
    return [];
  }

  const renderItem: CustomSeriesRenderItem = (params, api) => {
    const run = runs[params.dataIndex];
    if (!run) {
      return null;
    }

    const pixels = (points: Point[]) => points.map(point => api.coord(point) as Point);
    const over = run.map(([timestamp]): Point => [timestamp, ceiling.get(timestamp) ?? 0]);

    return {
      type: 'polyline',
      silent: true,
      // Over an area's fill (0) and low confidence stripes (5), under its line (10)
      z2: 7,
      shape: {points: pixels(run)},
      // Kept to the layers over the boundary, so it only shows over the line
      clipPath: {
        type: 'polygon',
        shape: {points: pixels([...run, ...over.reverse()])},
      },
      style: {
        fill: 'none',
        stroke: color,
        lineWidth: AREA_LINE_WIDTH + 2 * SEPARATION,
        lineJoin: 'round',
      },
    };
  };

  return [
    {
      id: `${STACK_SEPARATORS_PREFIX}areas-${yAxisIndex}`,
      name: `${STACK_SEPARATORS_PREFIX}areas-${yAxisIndex}`,
      type: 'custom',
      yAxisIndex,
      data: runs.map(run => [run[0]![0], run.at(-1)![0]]),
      // Mapping only `x` keeps the values out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem,
      // The same `z` as line series, so `z2` places the separators between an
      // area's fill and its line
      z: 3,
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    },
  ];
}

export const STACK_SEPARATORS_PREFIX = '__stack_separators__';
