import {useMemo} from 'react';

import {useResolvedTheme} from '@sentry/scraps/theme';

import type {ChartType} from 'sentry/chartcuterie/types';
import {LineChart as EChartsLineChart} from 'sentry/components/charts/lineChart';
import type {PageFilterDatetime} from 'sentry/types/core';
import {getUtcToLocalDateObject} from 'sentry/utils/dates';
import {
  getBreakpointChartOptionsFromData,
  type BreakpointEvidenceData,
  type EventBreakpointChartData,
} from 'sentry/views/performance/trends/charts/breakpointChartOptions';

interface ChartProps {
  chartType: ChartType;
  datetime: PageFilterDatetime;
  evidenceData: BreakpointEvidenceData;
  percentileData: EventBreakpointChartData['percentileData'];
  resolvedAt?: EventBreakpointChartData['resolvedAt'];
}

export function LineChart({
  datetime,
  percentileData,
  evidenceData,
  chartType,
  resolvedAt,
}: ChartProps) {
  const theme = useResolvedTheme();
  const normalizedDateTime = {
    period: datetime.period,
    start: datetime.start ? getUtcToLocalDateObject(datetime.start) : undefined,
    end: datetime.end ? getUtcToLocalDateObject(datetime.end) : undefined,
    utc: datetime.utc ?? undefined,
  };

  const {series, chartOptions} = useMemo(() => {
    return getBreakpointChartOptionsFromData(
      {percentileData, evidenceData, resolvedAt},
      chartType,
      theme
    );
  }, [percentileData, evidenceData, resolvedAt, chartType, theme]);

  return (
    <EChartsLineChart
      {...normalizedDateTime}
      {...chartOptions}
      isGroupedByDate
      showTimeInTooltip
      series={series}
    />
  );
}
