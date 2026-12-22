// eslint-disable-next-line no-restricted-imports
import color from 'color';
import type {BarSeriesOption, LineSeriesOption} from 'echarts';

import {createBarSeries} from 'sentry/components/charts/series/barSeries';
import type {ReactEchartsRef} from 'sentry/types/echarts';
import {formatXAxisValue} from 'sentry/views/dashboards/widgets/categoricalSeriesWidget/formatters/formatXAxisValue';
import type {CategoricalSeries} from 'sentry/views/dashboards/widgets/common/types';

import {
  CategoricalDataSeries,
  type CategoricalDataSeriesConfig,
  type CategoricalPlottingOptions,
} from './categoricalDataSeries';
import type {CategoricalPlottable} from './plottable';

/**
 * A plottable that renders a categorical bar series.
 */
export class Bars extends CategoricalDataSeries implements CategoricalPlottable {
  constructor(
    categoricalSeries: CategoricalSeries,
    config: CategoricalDataSeriesConfig = {}
  ) {
    super(categoricalSeries, config);
  }

  handleChartRef?: (ref: ReactEchartsRef) => void;

  onClick(_dataIndex: number): void {}

  onHighlight(dataIndex: number): void {
    const item = this.categoricalSeries.values[dataIndex];
    if (item && this.config?.onHighlight) {
      this.config.onHighlight(item, dataIndex);
    }
  }

  onDownplay(_dataIndex: number): void {}

  toSeries(
    plottingOptions: CategoricalPlottingOptions
  ): Array<BarSeriesOption | LineSeriesOption> {
    const colorOption = plottingOptions.color ?? this.config?.color ?? undefined;
    const colorObject = colorOption ? color(colorOption) : undefined;

    return [
      createBarSeries({
        name: this.name,
        yAxisIndex: 0,
        xAxisIndex: 0,
        color: colorOption,
        emphasis: {
          itemStyle: colorObject
            ? {
                color:
                  colorObject.luminosity() > 0.5
                    ? colorObject.darken(0.1).string()
                    : colorObject.lighten(0.1).string(),
              }
            : undefined,
        },
        animation: false,
        itemStyle: {opacity: 1},
        data: this.categoricalSeries.values.map(item =>
          // This name must match with the `data` setting of the `xAxis` config
          // in ECharts. ECharts wants both a full list of the categories for
          // the X axis, and for the series data points to specify the name.
          [formatXAxisValue(item.category), item.value]
        ),
      }),
    ];
  }
}
