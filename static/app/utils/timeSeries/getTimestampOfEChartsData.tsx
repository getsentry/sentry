import type {CallbackDataParams} from 'echarts/types/dist/shared';

/**
 * The timestamp of an ECharts data point, if it has one. Time series points are
 * `[timestamp, value]` tuples (see `timeSeriesItemToEChartsDataPoint`), so this
 * reads the first element when it's a number.
 */
export function getTimestampOfEChartsData(
  param: Pick<CallbackDataParams, 'value'> | undefined
): number | undefined {
  const timestamp = Array.isArray(param?.value) ? param.value[0] : undefined;
  return typeof timestamp === 'number' ? timestamp : undefined;
}
