import {useCallback} from 'react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';
import type {BarSeriesOption, LegendComponentOption, SeriesOption} from 'echarts';

import type {SelectValue} from '@sentry/scraps/select';
import type {Theme} from '@sentry/scraps/theme';
import {useResolvedTheme} from '@sentry/scraps/theme';

import type {BaseChartProps} from 'sentry/components/charts/baseChart';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {legend as makeLegend} from 'sentry/components/charts/components/legend';
import {createXAxisOptions} from 'sentry/components/charts/components/xAxis';
import {createBarSeries} from 'sentry/components/charts/series/barSeries';
import {ChartContainer, HeaderTitleLegend} from 'sentry/components/charts/styles';
import {useChartZoom} from 'sentry/components/charts/useChartZoom';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {updateDateTime} from 'sentry/components/pageFilters/actions';
import {Panel} from 'sentry/components/panels/panel';
import {Placeholder} from 'sentry/components/placeholder';
import {DATA_CATEGORY_INFO} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {DataCategory, IntervalPeriod} from 'sentry/types/core';
import type {EChartDataZoomHandler} from 'sentry/types/echarts';
import {defined} from 'sentry/utils/defined';
import {parsePeriodToHours} from 'sentry/utils/duration/parsePeriodToHours';
import {statsPeriodToDays} from 'sentry/utils/duration/statsPeriodToDays';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {formatUsageWithUnits} from 'sentry/views/organizationStats/utils';

import {
  getTooltipFormatter,
  getXAxisDates,
  getXAxisLabelVisibility,
  getZoomDateRange,
} from './utils';

type CategoryOption = {
  /**
   * Scale of y-axis with no usage data.
   */
  yAxisMinInterval: number;
} & SelectValue<DataCategory>;

export const CHART_OPTIONS_DATACATEGORY = [
  ...Object.values(DATA_CATEGORY_INFO)
    .filter(categoryInfo => categoryInfo.statsInfo.showExternalStats)
    .map(categoryInfo => ({
      label: categoryInfo.titleName,
      value: categoryInfo.plural,
      disabled: false,
      yAxisMinInterval: categoryInfo.statsInfo.yAxisMinInterval,
    })),
] satisfies CategoryOption[];

export enum ChartDataTransform {
  CUMULATIVE = 'cumulative',
  PERIODIC = 'periodic',
}

export const CHART_OPTIONS_DATA_TRANSFORM: Array<SelectValue<ChartDataTransform>> = [
  {label: t('Cumulative'), value: ChartDataTransform.CUMULATIVE, disabled: false},
  {label: t('Periodic'), value: ChartDataTransform.PERIODIC, disabled: false},
];

export const enum SeriesTypes {
  ACCEPTED = 'Accepted',
  ACCEPTED_STORED = 'Accepted (stored)',
  FILTERED = 'Filtered',
  RATE_LIMITED = 'Rate Limited',
  INVALID = 'Invalid',
  CLIENT_DISCARD = 'Client Discard',
  PROJECTED = 'Projected',
}

export type UsageChartProps = {
  dataCategory: DataCategory;
  dataTransform: ChartDataTransform;
  usageDateEnd: string;
  usageDateStart: string;
  /**
   * Usage data to draw on chart
   */
  usageStats: ChartStats;
  /**
   * Config for category dropdown options
   */
  categoryOptions?: CategoryOption[];
  /**
   * Additional data to draw on the chart alongside usage
   */
  chartSeries?: SeriesOption[];
  /**
   * Replace default tooltip
   */
  chartTooltip?: BaseChartProps['tooltip'];
  /**
   * Lets people drag across the chart to select a date range, which updates
   * the page date filter.
   */
  enableZoom?: boolean;
  errors?: Record<string, Error>;
  /**
   * Modify the usageStats using the transformation method selected.
   * If the parent component will handle the data transformation, you should
   *    replace this prop with "(s) => {return s}"
   */
  handleDataTransformation?: (
    stats: Readonly<ChartStats>,
    transform: Readonly<ChartDataTransform>
  ) => ChartStats;
  isError?: boolean;
  isLoading?: boolean;
  /**
   * Selected map of each legend item.
   * Default to be selected if item is not in the map
   */
  legendSelected?: Record<string, boolean>;
  onLegendSelectChanged?: BaseChartProps['onLegendSelectChanged'];
  /**
   * Intervals between the x-axis values
   */
  usageDateInterval?: IntervalPeriod;
  /**
   * Display datetime in UTC
   */
  usageDateShowUtc?: boolean;
  yAxisFormatter?: (val: number) => string;
};

/**
 * When the data transformation is set to cumulative, the chart will display
 * the total sum of the data points up to that point.
 */
const cumulativeTotalDataTransformation: UsageChartProps['handleDataTransformation'] = (
  stats,
  transform
) => {
  const chartData: ChartStats = {
    accepted: [],
    filtered: [],
    rateLimited: [],
    invalid: [],
    clientDiscard: [],
    projected: [],
    reserved: [],
    onDemand: [],
  };
  const isCumulative = transform === ChartDataTransform.CUMULATIVE;

  Object.keys(stats).forEach(k => {
    let count = 0;

    (chartData as any)[k] = (stats as any)[k].map((stat: any) => {
      const [x, y] = stat.value;
      count = isCumulative ? count + y : y;

      return {...stat, value: [x, count]};
    });
  });

  return chartData;
};

const getUnitYaxisFormatter =
  (dataCategory: UsageChartProps['dataCategory']) => (val: number) =>
    formatUsageWithUnits(val, dataCategory, {isAbbreviated: true, useUnitScaling: true});

export type ChartStats = {
  accepted: NonNullable<BarSeriesOption['data']>;
  projected: NonNullable<BarSeriesOption['data']>;
  accepted_stored?: NonNullable<BarSeriesOption['data']>;
  clientDiscard?: NonNullable<BarSeriesOption['data']>;
  dropped?: NonNullable<BarSeriesOption['data']>;
  filtered?: NonNullable<BarSeriesOption['data']>;
  invalid?: NonNullable<BarSeriesOption['data']>;
  onDemand?: NonNullable<BarSeriesOption['data']>;
  rateLimited?: NonNullable<BarSeriesOption['data']>;
  reserved?: NonNullable<BarSeriesOption['data']>;
};

function chartMetadata({
  categoryOptions,
  dataCategory,
  usageStats,
  dataTransform,
  usageDateStart,
  usageDateEnd,
  usageDateInterval,
  usageDateShowUtc,
  handleDataTransformation,
}: Required<
  Pick<
    UsageChartProps,
    | 'categoryOptions'
    | 'dataCategory'
    | 'handleDataTransformation'
    | 'usageStats'
    | 'dataTransform'
    | 'usageDateStart'
    | 'usageDateEnd'
    | 'usageDateInterval'
    | 'usageDateShowUtc'
  >
>): {
  chartData: ChartStats;
  chartLabel: React.ReactNode;
  tooltipValueFormatter: (val?: number) => string;
  xAxisData: string[];
  xAxisLabelVisibility: Record<number, boolean>;
  yAxisMinInterval: number;
} {
  const selectDataCategory = categoryOptions.find(o => o.value === dataCategory);
  if (!selectDataCategory) {
    throw new Error('Selected item is not supported');
  }

  // Do not assume that handleDataTransformation is a pure function
  const chartData: ChartStats = {...handleDataTransformation(usageStats, dataTransform)};

  Object.keys(chartData).forEach(k => {
    const isProjected = k === SeriesTypes.PROJECTED;

    // Map the array and destructure elements to avoid side-effects
    (chartData as any)[k] = (chartData as any)[k]?.map((stat: any) => {
      return {
        ...stat,
        tooltip: {show: false},
        itemStyle: {opacity: isProjected ? 0.6 : 1},
      };
    });
  });

  // Use hours as common units
  const dataPeriod = statsPeriodToDays(undefined, usageDateStart, usageDateEnd) * 24;
  const barPeriod = parsePeriodToHours(usageDateInterval);
  if (dataPeriod < 0 || barPeriod < 0) {
    throw new Error('UsageChart: Unable to parse data time period');
  }

  const {label, yAxisMinInterval} = selectDataCategory;

  /**
   * UsageChart needs to generate the X-Axis dates as props.usageStats may
   * not pass the complete range of X-Axis data points
   *
   * E.g. usageStats.accepted covers day 1-15 of a month, usageStats.projected
   * either covers day 16-30 or may not be available at all.
   */
  const xAxisDates = getXAxisDates(
    usageDateStart,
    usageDateEnd,
    usageDateShowUtc,
    usageDateInterval
  );

  const {xAxisLabelVisibility} = getXAxisLabelVisibility(dataPeriod, xAxisDates);

  return {
    chartLabel: label,
    chartData,
    xAxisData: xAxisDates,
    xAxisLabelVisibility,
    yAxisMinInterval,
    tooltipValueFormatter: getTooltipFormatter(dataCategory),
  };
}

const outputChartColors = (theme: Theme) => {
  return theme.chart.getColorPalette(5);
};

function UsageChartBody({
  usageDateStart,
  usageDateEnd,
  usageStats,
  dataCategory,
  dataTransform,
  chartSeries,
  chartTooltip,
  isLoading,
  isError,
  errors,
  categoryOptions = CHART_OPTIONS_DATACATEGORY,
  usageDateInterval = '1d',
  usageDateShowUtc = true,
  yAxisFormatter,
  handleDataTransformation = cumulativeTotalDataTransformation,
  legendSelected,
  onLegendSelectChanged,
  enableZoom = false,
}: UsageChartProps) {
  const theme = useResolvedTheme();
  const location = useLocation();
  const navigate = useNavigate();
  // The category x-axis reports bar indices instead of timestamps, so
  // `useChartZoom`'s timestamp handling is replaced with our own.
  const {isGroupedByDate: _isGroupedByDate, ...zoomRenderProps} = useChartZoom({
    disabled: !enableZoom,
  });

  const handleDataZoom = useCallback<EChartDataZoomHandler>(
    evt => {
      const payload = evt as {
        batch?: Array<{endValue?: number | null; startValue?: number | null}>;
        endValue?: number | null;
        startValue?: number | null;
      };
      const {startValue, endValue} = payload.batch?.[0] ?? payload;
      // Nullish values mean ECharts is restoring zoom history.
      if (!defined(startValue) || !defined(endValue)) {
        return;
      }

      const range = getZoomDateRange({
        startIndex: startValue,
        endIndex: endValue,
        dateStart: usageDateStart,
        interval: usageDateInterval,
      });
      if (!range) {
        return;
      }

      updateDateTime({period: null, ...range}, location, navigate);
    },
    [location, navigate, usageDateInterval, usageDateStart]
  );

  if (isLoading) {
    return (
      <Placeholder height="200px">
        <LoadingIndicator mini />
      </Placeholder>
    );
  }

  if (isError) {
    return (
      <Placeholder height="200px">
        <IconWarning size="sm" />
        <ErrorMessages data-test-id="error-messages">
          {errors &&
            Object.keys(errors).map(k => <span key={k}>{errors[k]?.message}</span>)}
        </ErrorMessages>
      </Placeholder>
    );
  }

  const yAxisLabelFormatter = yAxisFormatter ?? getUnitYaxisFormatter(dataCategory);

  const {
    chartData,
    tooltipValueFormatter,
    xAxisData,
    yAxisMinInterval,
    xAxisLabelVisibility,
  } = chartMetadata({
    categoryOptions,
    dataCategory,
    handleDataTransformation: handleDataTransformation!,
    usageStats,
    dataTransform,
    usageDateStart,
    usageDateEnd,
    usageDateInterval,
    usageDateShowUtc,
  });
  function chartLegendData(): LegendComponentOption['data'] {
    const legend: LegendComponentOption['data'] = [];

    if (!chartData.reserved || chartData.reserved.length === 0) {
      legend.push({name: SeriesTypes.ACCEPTED});
    }

    if ((chartData.filtered ?? []).length > 0) {
      legend.push({name: SeriesTypes.FILTERED});
    }

    if ((chartData.rateLimited ?? []).length > 0) {
      legend.push({name: SeriesTypes.RATE_LIMITED});
    }

    if ((chartData.invalid ?? []).length > 0) {
      legend.push({name: SeriesTypes.INVALID});
    }

    if ((chartData.clientDiscard ?? []).length > 0) {
      legend.push({name: SeriesTypes.CLIENT_DISCARD});
    }

    if (chartData.projected.length > 0) {
      legend.push({name: SeriesTypes.PROJECTED});
    }

    if (chartSeries) {
      chartSeries.forEach(chartOption => {
        if (chartOption.name) {
          legend.push({name: `${chartOption.name}`});
        }
      });
    }

    return legend;
  }

  const colors = outputChartColors(theme);

  const series: SeriesOption[] = [
    createBarSeries({
      name: SeriesTypes.ACCEPTED,
      data: chartData.accepted,
      stack: 'usage',
      legendHoverLink: false,
    }),
    ...(chartData.accepted_stored
      ? [
          createBarSeries({
            name: SeriesTypes.ACCEPTED,
            data: chartData.accepted_stored,
            barGap: '-100%',
            z: 3,
            silent: true,
            tooltip: {show: false},
            itemStyle: {
              decal: {
                color: theme.tokens.content.secondary,
                dashArrayX: [1, 0],
                dashArrayY: [3, 5],
                rotation: -Math.PI / 4,
              },
            },
            legendHoverLink: false,
          }),
        ]
      : []),
    createBarSeries({
      name: SeriesTypes.FILTERED,
      data: chartData.filtered,
      stack: 'usage',
      legendHoverLink: false,
    }),
    createBarSeries({
      name: SeriesTypes.RATE_LIMITED,
      data: chartData.rateLimited,
      stack: 'usage',
      legendHoverLink: false,
    }),
    createBarSeries({
      name: SeriesTypes.INVALID,
      data: chartData.invalid,
      stack: 'usage',
      legendHoverLink: false,
    }),
    createBarSeries({
      name: SeriesTypes.CLIENT_DISCARD,
      data: chartData.clientDiscard,
      stack: 'usage',
      legendHoverLink: false,
    }),
    createBarSeries({
      name: SeriesTypes.PROJECTED,
      data: chartData.projected,
      stack: 'usage',
      legendHoverLink: false,
    }),
    // Additional series passed by parent component
    ...(chartSeries || []),
  ];

  return (
    <BaseChart
      {...(enableZoom ? {...zoomRenderProps, onDataZoom: handleDataZoom} : {})}
      colors={colors}
      options={{aria: {decal: {show: true}}}}
      grid={{bottom: '3px', left: '3px', right: '10px', top: '40px'}}
      xAxis={createXAxisOptions({
        show: true,
        type: 'category',
        name: 'Date',
        data: xAxisData,
        axisTick: {alignWithLabel: true},
        axisLabel: {
          interval: function (index: number) {
            return xAxisLabelVisibility[index]!;
          },
          formatter: (label: string) => label.slice(0, 6), // Limit label to 6 chars
        },
        theme,
      })}
      yAxis={{
        min: 0,
        minInterval: yAxisMinInterval,
        axisLabel: {
          formatter: yAxisLabelFormatter,
          color: theme.tokens.content.secondary,
        },
      }}
      series={series}
      tooltip={
        chartTooltip
          ? chartTooltip
          : {
              // Trigger to axis prevents tooltip from redrawing when hovering
              // over individual bars
              trigger: 'axis',
              valueFormatter: tooltipValueFormatter,
            }
      }
      onLegendSelectChanged={onLegendSelectChanged}
      legend={makeLegend({
        right: 10,
        top: 5,
        data: chartLegendData(),
        theme,
        selected: legendSelected,
      })}
    />
  );
}

interface UsageChartPanelProps extends UsageChartProps {
  footer?: React.ReactNode;
  title?: React.ReactNode;
}

export function UsageChart({title, footer, ...props}: UsageChartPanelProps) {
  return (
    <Panel id="usage-chart" data-test-id="usage-chart">
      <ChartContainer>
        <HeaderTitleLegend>{title || t('Current Usage Period')}</HeaderTitleLegend>
        <UsageChartBody {...props} />
      </ChartContainer>
      {footer}
    </Panel>
  );
}

const ErrorMessages = styled('div')`
  display: flex;
  flex-direction: column;

  margin-top: ${p => p.theme.space.md};
  font-size: ${p => p.theme.font.size.sm};
`;
