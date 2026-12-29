// eslint-disable-next-line no-restricted-imports
import color from 'color';
import type {BarSeriesOption, LineSeriesOption} from 'echarts';

import {createBarSeries} from 'sentry/components/charts/series/barSeries';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {
  INCOMPLETE_BAR_OPACITY,
  LOW_CONFIDENCE_OPACITY,
} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';
import {hatchLinesDecal} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/hatchLinesDecal';
import {markLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/markLineColor';

import {
  ContinuousTimeSeries,
  DEFAULT_SEGMENT_BY,
  isMarkedLowConfidence,
  type ContinuousTimeSeriesConfig,
  type ContinuousTimeSeriesPlottingOptions,
} from './continuousTimeSeries';
import type {Plottable} from './plottable';

interface BarsConfig extends ContinuousTimeSeriesConfig {
  barWidth?: BarSeriesOption['barWidth'];
  onClick?: (item: TimeSeriesItem) => void;
  onDownplay?: (item: TimeSeriesItem) => void;
  onHighlight?: (item: TimeSeriesItem) => void;
  /**
   * Stack name. If provided, bar plottables with the same stack will be stacked visually.
   */
  stack?: string;
}

export class Bars extends ContinuousTimeSeries<BarsConfig> implements Plottable {
  onClick(dataIndex: number): void {
    const item = this.timeSeries.values[dataIndex];
    if (item) {
      this.config?.onClick?.(item);
    }
  }

  onHighlight(dataIndex: number): void {
    const item = this.timeSeries.values[dataIndex];
    if (item) {
      this.config?.onHighlight?.(item);
    }
  }

  onDownplay(dataIndex: number): void {
    const item = this.timeSeries.values[dataIndex];
    if (item) {
      this.config?.onDownplay?.(item);
    }
  }

  toSeries(
    plottingOptions: ContinuousTimeSeriesPlottingOptions
  ): Array<BarSeriesOption | LineSeriesOption> {
    const {config = {}} = this;
    const segmentBy = plottingOptions.segmentBy ?? DEFAULT_SEGMENT_BY;

    const colorValue = plottingOptions.color ?? config.color ?? undefined;
    const colorObject = color(colorValue);
    const scaledTimeSeries = this.scaleToUnit(plottingOptions.unit);

    const {lowConfidenceStripes} = plottingOptions;
    const stripesDecal =
      lowConfidenceStripes && colorValue
        ? hatchLinesDecal(markLineColor(colorValue))
        : null;

    return [
      createBarSeries({
        name: this.name,
        stack: config.stack,
        barWidth: config.barWidth,
        yAxisIndex: plottingOptions.yAxisPosition === 'left' ? 0 : 1,
        color: colorValue,
        emphasis: {
          itemStyle: {
            color:
              colorObject.luminosity() > 0.5
                ? colorObject.darken(0.1).string()
                : colorObject.lighten(0.1).string(),
          },
        },
        animation: false,
        itemStyle: {
          color: params => {
            const datum = scaledTimeSeries.values[params.dataIndex]!;

            if (segmentBy.includes('completeness') && datum.incomplete) {
              return colorObject.alpha(INCOMPLETE_BAR_OPACITY).string();
            }

            if (segmentBy.includes('confidence') && datum.confidence === 'low') {
              return colorObject.alpha(LOW_CONFIDENCE_OPACITY).string();
            }

            return colorValue;
          },
          opacity: 1,
        },
        data: scaledTimeSeries.values.map(datum => {
          const dataPoint = this.toDataPoint(datum, segmentBy);

          // ECharts takes a decal in `itemStyle`. A data item's own `itemStyle`
          // overrides the series' for that bar only, so only low confidence bars
          // get stripes
          return stripesDecal && isMarkedLowConfidence(datum)
            ? {...dataPoint, itemStyle: {decal: stripesDecal}}
            : dataPoint;
        }),
      }),
    ];
  }
}
