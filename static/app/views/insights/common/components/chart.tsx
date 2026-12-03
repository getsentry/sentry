import type {RefObject} from 'react';
import {createContext, useEffect, useMemo, useReducer, useRef} from 'react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';
import * as echarts from 'echarts/core';
import type {
  TooltipFormatterCallback,
  TopLevelFormatterParams,
  XAXisOption,
} from 'echarts/types/dist/shared';
import max from 'lodash/max';
import min from 'lodash/min';

import {useResolvedTheme} from '@sentry/scraps/theme';

import type {AreaChartProps} from 'sentry/components/charts/areaChart';
import {AreaChart} from 'sentry/components/charts/areaChart';
import {BaseChart} from 'sentry/components/charts/baseChart';
import ChartZoom, {type ZoomRenderProps} from 'sentry/components/charts/chartZoom';
import type {FormatterOptions} from 'sentry/components/charts/components/tooltip';
import {getFormatter} from 'sentry/components/charts/components/tooltip';
import {ErrorPanel} from 'sentry/components/charts/errorPanel';
import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {TransitionChart} from 'sentry/components/charts/transitionChart';
import {TransparentLoadingMask} from 'sentry/components/charts/transparentLoadingMask';
import {isChartHovered} from 'sentry/components/charts/utils';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {
  createIngestionSeries,
  getIngestionDelayBucketCount,
} from 'sentry/components/metrics/chart/chart';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {ReactEchartsRef, Series} from 'sentry/types/echarts';
import {
  axisLabelFormatter,
  getDurationUnit,
  tooltipFormatter,
} from 'sentry/utils/discover/charts';
import type {AggregationOutputType} from 'sentry/utils/discover/fields';
import {aggregateOutputType} from 'sentry/utils/discover/fields';

import {ChartType} from './chartTypes';

export {ChartType, isChartType} from 'sentry/views/insights/common/components/chartTypes';

const STARFISH_CHART_GROUP = 'starfish_chart_group';

type PairOfSeries = [Series[], Series[]];

interface ChartRenderingProps {
  height: number;
  isFullscreen: boolean;
}

export const ChartRenderingContext = createContext<ChartRenderingProps | null>(null);

type Props = {
  data: Series[];
  loading: boolean;
  type: ChartType.LINE | ChartType.AREA;
  aggregateOutputFormat?: AggregationOutputType;
  chartColors?: string[] | readonly string[];
  dataMax?: number;
  error?: Error | null;
  grid?: AreaChartProps['grid'];
  height?: number;
  hideYAxisSplitLine?: boolean;
  stacked?: boolean;
  tooltipFormatterOptions?: FormatterOptions;
};

function ChartWithSeries({
  areaChartProps,
  chartRef,
  colors,
  grid,
  height,
  incompleteSeries,
  series,
  stacked,
  type,
  xAxis,
  zoomRenderProps,
}: {
  areaChartProps: Omit<AreaChartProps, 'series'>;
  chartRef: RefObject<ReactEchartsRef | null>;
  colors: string[] | readonly string[];
  incompleteSeries: Series[];
  series: Series[];
  type: ChartType.LINE | ChartType.AREA;
  xAxis: XAXisOption;
  zoomRenderProps: ZoomRenderProps;
  grid?: AreaChartProps['grid'];
  height?: number;
  stacked?: boolean;
}) {
  if (type === ChartType.LINE) {
    return (
      <BaseChart
        {...zoomRenderProps}
        ref={chartRef}
        height={height}
        xAxis={xAxis}
        yAxes={areaChartProps.yAxes}
        tooltip={areaChartProps.tooltip}
        colors={colors}
        grid={grid}
        series={[
          ...series.map(({seriesName, data: seriesData, ...options}) =>
            createLineSeries({
              ...options,
              name: seriesName,
              data: seriesData?.map(({value, name}) => [name, value]),
              animation: false,
              animationThreshold: 1,
              animationDuration: 0,
            })
          ),
          ...incompleteSeries.map(({seriesName, data: seriesData, ...options}) =>
            createLineSeries({
              ...options,
              name: seriesName,
              data: seriesData?.map(({value, name}) => [name, value]),
              animation: false,
              animationThreshold: 1,
              animationDuration: 0,
            })
          ),
        ]}
      />
    );
  }

  return (
    <AreaChart
      ref={chartRef}
      height={height}
      {...zoomRenderProps}
      series={[...series, ...incompleteSeries]}
      xAxis={xAxis}
      stacked={stacked}
      colors={colors}
      {...areaChartProps}
    />
  );
}

export function Chart({
  data,
  dataMax,
  loading,
  height,
  grid,
  chartColors,
  type,
  stacked,
  hideYAxisSplitLine,
  aggregateOutputFormat,
  tooltipFormatterOptions = {},
  error,
}: Props) {
  const theme = useResolvedTheme();
  const pageFilters = usePageFilters();
  const {start, end, period, utc} = pageFilters.selection.datetime;

  const chartRef = useRef<ReactEchartsRef>(null);

  // oxlint-disable-next-line react/refs
  const echartsInstance = chartRef?.current?.getEchartsInstance?.();
  if (echartsInstance && !echartsInstance.group) {
    echartsInstance.group = STARFISH_CHART_GROUP;
  }

  const colors = chartColors ?? theme.chart.getColorPalette(4);

  const durationOnly =
    aggregateOutputFormat === 'duration' ||
    data.every(value => aggregateOutputType(value.seriesName) === 'duration');
  const percentOnly =
    aggregateOutputFormat === 'percentage' ||
    data.every(value => aggregateOutputType(value.seriesName) === 'percentage');

  if (!dataMax) {
    dataMax = durationOnly
      ? computeAxisMax(data, stacked)
      : percentOnly
        ? computeMax(data)
        : undefined;
    // Fix an issue where max == 1 for duration charts would look funky cause we round
    if (dataMax === 1 && durationOnly) {
      dataMax += 1;
    }
  }

  let series: Series[] = data.map((values, index) => ({
    ...values,
    yAxisIndex: 0,
    xAxisIndex: 0,
    id: values.seriesName,
    color: colors[index],
  }));
  let incompleteSeries: Series[] = [];

  const bucketSize =
    new Date(series[0]?.data[1]?.name!).getTime() -
    new Date(series[0]?.data[0]?.name!).getTime();
  const lastBucketTimestamp = new Date(
    series[0]?.data?.[series[0]?.data?.length - 1]?.name!
  ).getTime();
  const ingestionBuckets = useMemo(() => {
    if (isNaN(bucketSize) || isNaN(lastBucketTimestamp)) {
      return 1;
    }
    return getIngestionDelayBucketCount(bucketSize, lastBucketTimestamp);
  }, [bucketSize, lastBucketTimestamp]);

  const seriesToShow = series.map(serie => {
    const ingestionSeries = createIngestionSeries(serie, ingestionBuckets, type);
    // this helper causes all the incomplete series to stack, here we remove the stacking
    if (!stacked) {
      for (const s of ingestionSeries) {
        delete s.stack;
      }
    }
    return ingestionSeries;
  });

  [series, incompleteSeries] = seriesToShow.reduce<PairOfSeries>(
    (acc: PairOfSeries, serie: Series[], index: number) => {
      const [trimmed, incomplete] = acc;
      const {markLine: _, ...incompleteSerie} = serie[1] ?? {};

      return [
        [...trimmed, {...serie[0]!, color: colors[index]!}],
        [
          ...incomplete,
          ...(Object.keys(incompleteSerie).length > 0 ? [incompleteSerie] : []),
        ],
      ] as PairOfSeries;
    },
    [[], []]
  );

  const yAxes = [
    {
      minInterval: getDurationUnit(data),
      max: dataMax,
      type: 'value',
      axisLabel: {
        color: theme.tokens.content.secondary,
        formatter(value: number) {
          return axisLabelFormatter(
            value,
            aggregateOutputFormat ?? aggregateOutputType(data[0]!.seriesName),
            true,
            getDurationUnit(data)
          );
        },
      },
      splitLine: hideYAxisSplitLine ? {show: false} : undefined,
    },
  ];

  const xAxis: XAXisOption = {
    show: false,
    axisLabel: {show: true, margin: 0},
    axisLine: {show: false},
  };

  const formatter: TooltipFormatterCallback<TopLevelFormatterParams> = (
    params,
    asyncTicket
  ) => {
    // Only show the tooltip if the current chart is hovered
    // as chart groups trigger the tooltip for all charts in the group when one is hoverered
    if (!isChartHovered(chartRef?.current)) {
      return '';
    }
    let deDupedParams = params;
    if (Array.isArray(params)) {
      const uniqueSeries = new Set<string>();
      deDupedParams = params.filter(param => {
        // Filter null values from tooltip
        // @ts-expect-error TS(7053): Element implicitly has an 'any' type because expre... Remove this comment to see the full error message
        if (param.value[1] === null) {
          return false;
        }

        // @ts-expect-error TS(2345): Argument of type 'string | undefined' is not assig... Remove this comment to see the full error message
        if (uniqueSeries.has(param.seriesName)) {
          return false;
        }
        // @ts-expect-error TS(2345): Argument of type 'string | undefined' is not assig... Remove this comment to see the full error message
        uniqueSeries.add(param.seriesName);
        return true;
      });
    }
    // Return undefined to use default formatter
    return getFormatter({
      isGroupedByDate: true,
      showTimeInTooltip: true,
      truncate: true,
      utc: utc ?? false,
      valueFormatter: (value, seriesName) => {
        return tooltipFormatter(
          value,
          aggregateOutputFormat ?? aggregateOutputType(seriesName)
        );
      },
      ...tooltipFormatterOptions,
    })(deDupedParams, asyncTicket);
  };

  const areaChartProps = {
    seriesOptions: {showSymbol: false},
    grid,
    yAxes,
    utc,
    isGroupedByDate: true,
    showTimeInTooltip: true,
    tooltip: {
      formatter,
      trigger: 'axis',
      axisPointer: {type: 'cross', label: {show: false}},
      valueFormatter: (value, seriesName) => {
        return tooltipFormatter(
          value,
          aggregateOutputFormat ??
            aggregateOutputType(data?.length ? data[0]!.seriesName : seriesName)
        );
      },
      nameFormatter(value: string) {
        return value === 'epm()' ? 'tpm()' : value;
      },
    },
  } as Omit<AreaChartProps, 'series'>;

  const chart = error ? (
    <ErrorPanel height={`${height}px`} data-test-id="chart-error-panel">
      <IconWarning variant="muted" size="lg" />
    </ErrorPanel>
  ) : (
    <ChartZoom saveOnZoom period={period} start={start} end={end} utc={utc}>
      {zoomRenderProps => (
        <ChartWithSeries
          areaChartProps={areaChartProps}
          chartRef={chartRef}
          colors={colors}
          grid={grid}
          height={height}
          incompleteSeries={incompleteSeries}
          series={series}
          stacked={stacked}
          type={type}
          xAxis={xAxis}
          zoomRenderProps={zoomRenderProps}
        />
      )}
    </ChartZoom>
  );

  return (
    <TransitionChart
      loading={loading}
      reloading={loading}
      height={height ? `${height}px` : undefined}
    >
      <LoadingScreen loading={loading} />
      {chart}
    </TransitionChart>
  );
}

function computeMax(data: Series[]) {
  const valuesDict = data.map(value => value.data.map(point => point.value));

  return max(valuesDict.map(max)) as number;
}

// adapted from https://stackoverflow.com/questions/11397239/rounding-up-for-a-graph-maximum
function computeAxisMax(data: Series[], stacked?: boolean) {
  // assumes min is 0
  let maxValue = 0;
  if (data.length > 1 && stacked) {
    for (const serie of data) {
      maxValue += max(serie.data.map(point => point.value))!;
    }
  } else {
    maxValue = computeMax(data);
  }

  if (maxValue <= 1) {
    return 1;
  }

  const power = Math.log10(maxValue);
  const magnitude = min([max([10 ** (power - Math.floor(power)), 0]), 10]);

  let scale: number;
  if (magnitude <= 2.5) {
    scale = 0.2;
  } else if (magnitude <= 5) {
    scale = 0.5;
  } else if (magnitude <= 7.5) {
    scale = 1;
  } else {
    scale = 2;
  }

  const step = 10 ** Math.floor(power) * scale;
  return Math.ceil(Math.ceil(maxValue / step) * step);
}

export function useSynchronizeCharts(
  charts: number,
  ready: boolean,
  group: string = STARFISH_CHART_GROUP
) {
  // Tries to connect all the charts under the same group so the cursor is shared.
  const [, forceUpdate] = useReducer(x => x + 1, 0);

  useEffect(() => {
    if (charts && ready) {
      echarts?.connect?.(group);

      // need to force a re-render otherwise only the currently visible charts
      // in the group will end up connected
      forceUpdate();
    }
  }, [
    charts, // this re-connects when new charts are added/removed
    ready, // this waits until the chart data has loaded before attempting to connect
    group,
  ]);
}

const StyledTransparentLoadingMask = styled((props: any) => (
  <TransparentLoadingMask {...props} maskBackgroundColor="transparent" />
))`
  display: flex;
  justify-content: center;
  align-items: center;
`;

function LoadingScreen({loading}: {loading: boolean}) {
  if (!loading) {
    return null;
  }
  return (
    <StyledTransparentLoadingMask visible={loading}>
      <LoadingIndicator mini />
    </StyledTransparentLoadingMask>
  );
}
