import type {Theme} from '@emotion/react';
import type {CustomSeriesOption, CustomSeriesRenderItem} from 'echarts';

import {
  bucketSlot,
  clampRange,
  type CartesianCoordSys,
} from 'sentry/components/charts/bands/bandShapes';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import type {
  Plottable,
  PlottableConfidence,
  PlottableTimeSeriesValueType,
} from './plottable';

type FocusAreaConfig = {
  barInterval: number;
  dataType: PlottableTimeSeriesValueType;
  name: string;
  onClick?: (range: TimeRange) => void;
  opacity?: number;
};

type FocusAreaPlottingOptions = {theme: Theme};

/**
 * A full-height wash behind the bars of a stretch of a bar chart.
 *
 * Unlike time series plottables, it has no data of its own, so it never takes
 * up a legend item or a tooltip row, and it doesn't widen the chart's time range.
 */
export class FocusArea implements Plottable {
  range: TimeRange;
  config: Readonly<FocusAreaConfig>;
  confidence: PlottableConfidence = 'full';
  dataUnit = null;
  needsColor = false;
  isEmpty = false;
  start = null;
  end = null;

  constructor(range: TimeRange, config: FocusAreaConfig) {
    this.range = range;
    this.config = config;
  }

  get name(): string {
    return this.config.name;
  }

  get dataType(): PlottableTimeSeriesValueType {
    return this.config.dataType;
  }

  get label(): string {
    return this.config.name;
  }

  onClick(): void {
    this.config.onClick?.(this.range);
  }

  toSeries({theme}: FocusAreaPlottingOptions): CustomSeriesOption[] {
    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const slot = bucketSlot(this.range, api, this.config.barInterval);
      if (!slot) {
        return null;
      }

      const {x, y, width, height} = params.coordSys as CartesianCoordSys;
      const {left, right} = clampRange(slot, {left: x, right: x + width});
      return {
        type: 'rect',
        silent: !this.config.onClick,
        emphasisDisabled: true,
        shape: {x: left, y, width: right - left, height},
        style: {
          fill: theme.tokens.graphics.accent.vibrant,
          opacity: this.config.opacity ?? WASH_OPACITY,
        },
      };
    };

    return [
      {
        id: this.name,
        name: this.name,
        type: 'custom',
        // Only the start, so neither timestamp lands on the Y axis or widens the X axis
        data: [[this.range.start]],
        encode: {x: 0},
        renderItem,
        // Bar series default to 2, so the wash sits behind the bars
        z: 1,
        silent: !this.config.onClick,
        animation: false,
        legendHoverLink: false,
        tooltip: {show: false},
      },
    ];
  }
}

const WASH_OPACITY = 0.2;
