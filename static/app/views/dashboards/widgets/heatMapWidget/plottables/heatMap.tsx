import type {CustomSeriesOption, CustomSeriesRenderItem, SeriesOption} from 'echarts';

import type {Theme} from '@sentry/scraps/theme';

import {defined} from 'sentry/utils/defined';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {ECHARTS_MISSING_DATA_VALUE} from 'sentry/utils/timeSeries/timeSeriesItemToEChartsDataPoint';
import {isAPlottableTimeSeriesValueType} from 'sentry/views/dashboards/widgets/common/typePredicates';
import type {
  HeatMapItem,
  HeatMapSeries,
  HeatMapValueUnit,
} from 'sentry/views/dashboards/widgets/common/types';
import {LOW_CONFIDENCE_CELLS_NAME} from 'sentry/views/dashboards/widgets/heatMapWidget/settings';
import {createHeatMapColorScale} from 'sentry/views/dashboards/widgets/heatMapWidget/utils/heatMapColorScale';
import type {PlottableConfidence} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {FALLBACK_TYPE} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';
import {hatchLinesDecal} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/hatchLinesDecal';
import {markLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/markLineColor';

import type {HeatMapPlottable, PlottableTimeSeriesValueType} from './heatMapPlottable';

type HeatMapPlottingOptions = {
  theme: Theme;
  /**
   * Stripes the colored cells of low confidence buckets in a contrasting
   * shade of their color
   */
  showConfidence?: boolean;
};

export function isLowConfidenceHeatMapItem(item: HeatMapItem): boolean {
  return item.confidence === 'low';
}

export class HeatMap implements HeatMapPlottable {
  readonly heatMapSeries: Readonly<HeatMapSeries>;
  readonly Zstart: number;
  readonly Zend: number;

  constructor(heatMapSeries: HeatMapSeries) {
    this.heatMapSeries = heatMapSeries;

    this.Zstart = heatMapSeries.meta.zAxis.start;
    this.Zend = heatMapSeries.meta.zAxis.end;
  }

  get isEmpty(): boolean {
    return this.heatMapSeries.values.every(item => item.zAxis === null);
  }

  get confidence(): PlottableConfidence {
    const values = this.heatMapSeries.values.filter(item => item.zAxis !== null);
    const lowCount = values.filter(isLowConfidenceHeatMapItem).length;

    if (lowCount > 0) {
      return lowCount === values.length ? 'low' : 'mixed';
    }

    return values.some(item => defined(item.confidence)) ? 'high' : 'full';
  }

  get yAxisValueType(): PlottableTimeSeriesValueType {
    return isAPlottableTimeSeriesValueType(this.heatMapSeries.meta.yAxis.valueType)
      ? this.heatMapSeries.meta.yAxis.valueType
      : FALLBACK_TYPE;
  }

  get yAxisValueUnit(): HeatMapValueUnit {
    return this.heatMapSeries.meta.yAxis.valueUnit;
  }

  /**
   * Stretches of time covered by low confidence X-axis buckets, merged where
   * they touch
   */
  get lowConfidenceRanges(): TimeRange[] {
    const bucketSize = this.heatMapSeries.meta.xAxis.bucketSize * 1000;

    return mergeTimeRanges(
      this.heatMapSeries.values
        .filter(isLowConfidenceHeatMapItem)
        .map(({xAxis}) => ({start: xAxis, end: xAxis + bucketSize}))
    );
  }

  toSeries(plottingOptions: HeatMapPlottingOptions): SeriesOption[] {
    const {heatMapSeries} = this;
    const {theme, showConfidence} = plottingOptions;

    // Color is driven by each cell's *rank* among populated cells (histogram
    // equalization) rather than its raw magnitude — see `heatMapColorScale` for
    // why. Build the scale once from the whole series.
    const colorScale = createHeatMapColorScale(
      heatMapSeries.values.map(item => item.zAxis)
    );

    const lowConfidenceCells = showConfidence
      ? heatMapSeries.values.flatMap(item => {
          if (!isLowConfidenceHeatMapItem(item) || item.zAxis === null) {
            return [];
          }

          // Position `0` is a transparent cell, so there's nothing to mark
          const colorPosition = colorScale.toColorPosition(item.zAxis);
          return colorPosition > 0 ? [[item.xAxis, item.yAxis, colorPosition]] : [];
        })
      : [];

    return [
      {
        name: 'heatmap', // Only one heat map is allowed per visualization, so this name doesn't have to be unique
        type: 'heatmap',
        // Each datum is `[x, y, colorPosition, rawCount]`. `colorPosition` (dim
        // 2) drives the color via `visualMap`; `rawCount` (dim 3) is carried
        // through untouched so the tooltip can show the true value. `encode`
        // tells ECharts which dim is the value so the extra dim is just payload.
        dimensions: ['x', 'y', 'colorPosition', 'rawCount'],
        encode: {x: 0, y: 1, value: 2, tooltip: [3]},
        data: heatMapSeries.values.map(item => {
          if (item.zAxis === null) {
            // Empty bucket: nothing to color or report.
            return [
              item.xAxis,
              item.yAxis,
              ECHARTS_MISSING_DATA_VALUE,
              ECHARTS_MISSING_DATA_VALUE,
            ];
          }
          return [
            item.xAxis,
            item.yAxis,
            colorScale.toColorPosition(item.zAxis),
            item.zAxis,
          ];
        }),
        emphasis: {
          itemStyle: {
            borderColor: theme.tokens.border.onVibrant.dark,
            borderWidth: parseInt(theme.border.xl.replace('px', ''), 10),
          },
        },
      },
      ...(lowConfidenceCells.length > 0
        ? [this.lowConfidenceCellsSeries(lowConfidenceCells)]
        : []),
    ];
  }

  /**
   * Marks drawn over the low confidence cells. Each is the cell's own shape,
   * since the `visualMap` that colors the cells leaves no room for a `decal`
   * on them. A cell is striped in a shade of its color at the same contrast as
   * a low confidence bar's stripes
   */
  private lowConfidenceCellsSeries(cells: number[][]): CustomSeriesOption {
    const renderItem: CustomSeriesRenderItem = (_params, api) => {
      const [x, y] = api.coord([api.value(0), api.value(1)]);
      const size = api.size?.([1, 1]);
      // The heat map's `visualMap` colors this series too, so each mark knows
      // its cell's color
      const cellColor = api.visual('color');
      if (
        !defined(x) ||
        !defined(y) ||
        !Array.isArray(size) ||
        typeof cellColor !== 'string'
      ) {
        return null;
      }

      // ECharts draws each cell half a pixel larger, so neighbors meet without seams
      const [width = 0, height = 0] = size.map(side => side + 0.5);
      const shape = {x: x - width / 2, y: y - height / 2, width, height};

      return {
        type: 'rect',
        silent: true,
        shape,
        style: {fill: 'transparent', decal: hatchLinesDecal(markLineColor(cellColor))},
      };
    };

    return {
      id: LOW_CONFIDENCE_CELLS_NAME,
      name: LOW_CONFIDENCE_CELLS_NAME,
      type: 'custom',
      data: cells,
      encode: {x: 0, y: 1},
      renderItem,
      // Over the heat map's cells
      z: 3,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };
  }
}
