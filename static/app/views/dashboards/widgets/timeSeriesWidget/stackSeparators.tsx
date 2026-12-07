import type {CustomSeriesOption, CustomSeriesRenderItem} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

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

type Point = [x: number, y: number];

type StackedValues = ReadonlyArray<Pick<TimeSeriesItem, 'timestamp' | 'value'>>;

export type BarStack = {
  /**
   * Values of each series in the stack, in the plotted unit, bottom to top
   */
  layers: StackedValues[];
  yAxisIndex: number;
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

type BarBoundary = {
  floor: number;
  /**
   * Place of the boundary's stack among the stacks side by side
   */
  slot: number;
  timestamp: number;
  top: number;
  yAxisIndex: number;
};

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
  const boundaries: BarBoundary[] = stacks.flatMap(({layers, yAxisIndex}, slot) => {
    const floors = new Map<number, number>();

    return layers.flatMap(values =>
      values.flatMap(({timestamp, value}) => {
        // ECharts stacks negative values down from the axis on their own, and
        // empty values draw nothing to separate
        if (value === null || value <= 0) {
          return [];
        }

        const floor = floors.get(timestamp) ?? 0;
        floors.set(timestamp, floor + value);

        return floor > 0
          ? [{slot, timestamp, floor, top: floor + value, yAxisIndex}]
          : [];
      })
    );
  });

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

  return [0, 1].flatMap(yAxisIndex => {
    const onAxis = boundaries.filter(boundary => boundary.yAxisIndex === yAxisIndex);
    if (onAxis.length === 0) {
      return [];
    }

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const boundary = onAxis[params.dataIndex];
      if (!boundary) {
        return null;
      }

      const [center = 0, floor = 0] = api.coord([boundary.timestamp, boundary.floor]);
      const [, top = 0] = api.coord([boundary.timestamp, boundary.top]);

      // The space each column of bars has, as ECharts finds it on a time axis:
      // the narrowest step between timestamps, or the whole plot for one
      const band = Number.isFinite(minimumGap)
        ? Math.abs((api.coord([boundary.timestamp + minimumGap, 0])[0] ?? 0) - center)
        : (params.coordSys as CartesianCoordSys).width;
      const width = Math.max(
        BAR_MIN_WIDTH,
        (band * (1 - columnGap)) / (slots + (slots - 1) * BAR_GAP)
      );
      const left =
        center -
        (width * (slots + (slots - 1) * BAR_GAP)) / 2 +
        boundary.slot * width * (1 + BAR_GAP);
      const height = Math.min(SEPARATION, floor - top);

      return {
        type: 'rect',
        silent: true,
        // Over bars (1), even when hover lifts them (11)
        z2: 100,
        shape: {x: left, y: floor - height, width, height},
        style: {fill: color},
      };
    };

    return [
      {
        id: `${STACK_SEPARATORS_PREFIX}bars-${yAxisIndex}`,
        name: `${STACK_SEPARATORS_PREFIX}bars-${yAxisIndex}`,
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
