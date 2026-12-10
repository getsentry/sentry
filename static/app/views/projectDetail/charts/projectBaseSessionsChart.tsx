import {Fragment, memo, useState} from 'react';
import type {Theme} from '@emotion/react';
import {IconWarning} from '@sentry/icons/warning';
import type {LegendComponentOption, LineSeriesOption} from 'echarts';

import {InfoTip} from '@sentry/scraps/info';
import {useResolvedTheme} from '@sentry/scraps/theme';

import type {Client} from 'sentry/api';
import {BarChart} from 'sentry/components/charts/barChart';
import type {ZoomRenderProps} from 'sentry/components/charts/chartZoom';
import {ChartZoom} from 'sentry/components/charts/chartZoom';
import {ErrorPanel} from 'sentry/components/charts/errorPanel';
import type {LineChartProps} from 'sentry/components/charts/lineChart';
import {LineChart} from 'sentry/components/charts/lineChart';
import {StackedAreaChart} from 'sentry/components/charts/stackedAreaChart';
import {HeaderTitleLegend} from 'sentry/components/charts/styles';
import {TransitionChart} from 'sentry/components/charts/transitionChart';
import {TransparentLoadingMask} from 'sentry/components/charts/transparentLoadingMask';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {EChartLegendSelectChangeHandler, Series} from 'sentry/types/echarts';
import type {Organization} from 'sentry/types/organization';
import type {ReleaseMetaBasic} from 'sentry/types/release';
import {getDynamicText} from 'sentry/utils/getDynamicText';
import {MINUTES_THRESHOLD_TO_DISPLAY_SECONDS} from 'sentry/utils/sessions';
import {useReleaseStats} from 'sentry/utils/useReleaseStats';
import {
  RELEASE_BUBBLE_SERIES_NAME,
  useReleaseBubbles,
} from 'sentry/views/explore/releases/releaseBubbles/useReleaseBubbles';
import {displayCrashFreePercent} from 'sentry/views/explore/releases/utils';
import {sessionTerm} from 'sentry/views/explore/releases/utils/sessionTerm';
import {DisplayModes} from 'sentry/views/projectDetail/displayModes';

import {ProjectSessionsAnrRequest} from './projectSessionsAnrRequest';
import ProjectSessionsChartRequest from './projectSessionsChartRequest';

type Props = {
  api: Client;
  displayMode:
    | DisplayModes.SESSIONS
    | DisplayModes.STABILITY_USERS
    | DisplayModes.ANR_RATE
    | DisplayModes.FOREGROUND_ANR_RATE
    | DisplayModes.STABILITY;
  onTotalValuesChange: (value: number | null) => void;
  organization: Organization;
  title: string;
  disablePrevious?: boolean;
  help?: string;
  query?: string;
};

export function ProjectBaseSessionsChart({
  title,
  organization,
  api,
  onTotalValuesChange,
  displayMode,
  help,
  disablePrevious,
  query,
}: Props) {
  const theme = useResolvedTheme();
  const {selection} = usePageFilters();

  const {projects, environments, datetime} = selection;
  const {start, end, period, utc} = datetime;

  const {releases} = useReleaseStats({projects, environments, datetime, query});

  const Request = [DisplayModes.ANR_RATE, DisplayModes.FOREGROUND_ANR_RATE].includes(
    displayMode
  )
    ? ProjectSessionsAnrRequest
    : ProjectSessionsChartRequest;

  return (
    <Fragment>
      {getDynamicText({
        value: (
          <ChartZoom period={period} start={start} end={end} utc={utc}>
            {zoomRenderProps => (
              <Request
                api={api}
                selection={selection}
                organization={organization}
                onTotalValuesChange={onTotalValuesChange}
                displayMode={displayMode}
                disablePrevious={disablePrevious}
                query={query}
              >
                {({
                  errored,
                  loading,
                  reloading,
                  timeseriesData,
                  previousTimeseriesData,
                  additionalSeries,
                }) => {
                  if (errored) {
                    return (
                      <ErrorPanel>
                        <IconWarning variant="muted" size="lg" />
                      </ErrorPanel>
                    );
                  }

                  return (
                    <TransitionChart loading={loading} reloading={reloading}>
                      <TransparentLoadingMask visible={reloading} />

                      <HeaderTitleLegend>
                        {title}
                        {help && <InfoTip size="sm" position="top" title={help} />}
                      </HeaderTitleLegend>

                      <Chart
                        theme={theme}
                        zoomRenderProps={zoomRenderProps}
                        reloading={reloading}
                        timeSeries={timeseriesData}
                        previousTimeSeries={
                          previousTimeseriesData ? [previousTimeseriesData] : undefined
                        }
                        releases={releases}
                        displayMode={displayMode}
                        additionalSeries={additionalSeries}
                      />
                    </TransitionChart>
                  );
                }}
              </Request>
            )}
          </ChartZoom>
        ),
        fixed: `${title} Chart`,
      })}
    </Fragment>
  );
}

type ChartProps = {
  displayMode:
    | DisplayModes.SESSIONS
    | DisplayModes.STABILITY
    | DisplayModes.STABILITY_USERS
    | DisplayModes.ANR_RATE
    | DisplayModes.FOREGROUND_ANR_RATE;
  reloading: boolean;
  theme: Theme;
  timeSeries: Series[];
  zoomRenderProps: ZoomRenderProps;
  additionalSeries?: LineSeriesOption[];
  previousTimeSeries?: Series[];
  releases?: ReleaseMetaBasic[];
};

const Chart = memo(
  function Chart({
    displayMode,
    theme,
    timeSeries,
    previousTimeSeries,
    releases,
    additionalSeries,
    zoomRenderProps,
  }: ChartProps) {
    const [seriesSelection, setSeriesSelection] = useState<Record<string, boolean>>({});

    const isCrashFree = [DisplayModes.STABILITY, DisplayModes.STABILITY_USERS].includes(
      displayMode
    );
    const isAnr = [DisplayModes.ANR_RATE, DisplayModes.FOREGROUND_ANR_RATE].includes(
      displayMode
    );

    const firstSeriesData = timeSeries[0]?.data;
    const firstPoint = firstSeriesData?.[0];
    const lastPoint = firstSeriesData?.at(-1);
    const {
      connectReleaseBubbleChartRef,
      onReleaseBubbleLegendSelectChanged,
      releaseBubbleSeries,
      releaseBubbleXAxis,
      releaseBubbleGrid,
      releaseBubbleYAxis,
    } = useReleaseBubbles({
      releases: isAnr ? undefined : releases,
      legendSelected: seriesSelection[RELEASE_BUBBLE_SERIES_NAME] ?? true,
      minTime: firstPoint ? new Date(firstPoint.name).getTime() : undefined,
      maxTime: lastPoint ? new Date(lastPoint.name).getTime() : undefined,
      yAxisIndex: 1,
    });
    const handleLegendSelectChanged: EChartLegendSelectChangeHandler = (
      params,
      instance
    ) => {
      onReleaseBubbleLegendSelectChanged(params, instance);
      setSeriesSelection({...params.selected});
    };

    const hideHealthyByDefault = timeSeries
      .filter(s => sessionTerm.healthy !== s.seriesName)
      .some(s => s.data.some(d => d.value > 0));

    const legend: LegendComponentOption = {
      right: 10,
      top: 0,
      icon: 'circle',
      itemHeight: 8,
      itemWidth: 8,
      itemGap: 12,
      align: 'left' as const,
      textStyle: {
        color: theme.tokens.content.primary,
        verticalAlign: 'top',
        fontSize: 11,
        fontFamily: theme.font.family.sans,
      },
      data: [
        ...timeSeries.map(s => s.seriesName),
        ...(previousTimeSeries ?? []).map(s => s.seriesName),
        ...(additionalSeries ?? []).map(s => s.name?.toString() ?? ''),
        ...(releaseBubbleSeries ? [RELEASE_BUBBLE_SERIES_NAME] : []),
      ],
      selected:
        Object.keys(seriesSelection).length === 0 && hideHealthyByDefault
          ? {[sessionTerm.healthy]: false}
          : seriesSelection,
    };

    const yAxis = isCrashFree
      ? {
          axisLabel: {formatter: (value: number) => displayCrashFreePercent(value)},
          scale: true,
          max: 100,
        }
      : isAnr
        ? {
            axisLabel: {
              formatter: (value: number) => displayCrashFreePercent(value, 0, 3, false),
            },
            scale: true,
          }
        : {min: 0};

    const chartOptions: Omit<LineChartProps, 'series'> = {
      grid: {left: '10px', right: '10px', top: '40px', bottom: 0, ...releaseBubbleGrid},
      xAxis: releaseBubbleXAxis,
      seriesOptions: {showSymbol: false},
      tooltip: {
        trigger: 'axis',
        truncate: 80,
        valueFormatter: (value: number | null) => {
          if (value === null) {
            return '\u2014';
          }

          if (isCrashFree) {
            return displayCrashFreePercent(value, 0);
          }

          if (isAnr) {
            return displayCrashFreePercent(value, 0, 3, false);
          }

          return typeof value === 'number' ? value.toLocaleString() : value;
        },
      },
      ...(releaseBubbleYAxis ? {yAxes: [yAxis, releaseBubbleYAxis]} : {yAxis}),
    };

    const ChartComponent = isCrashFree ? LineChart : isAnr ? BarChart : StackedAreaChart;
    return (
      <ChartComponent
        {...zoomRenderProps}
        {...chartOptions}
        ref={connectReleaseBubbleChartRef}
        legend={legend}
        series={timeSeries}
        additionalSeries={[
          ...(additionalSeries ?? []),
          ...(releaseBubbleSeries ? [releaseBubbleSeries] : []),
        ]}
        previousPeriod={previousTimeSeries}
        onLegendSelectChanged={handleLegendSelectChanged}
        minutesThresholdToDisplaySeconds={MINUTES_THRESHOLD_TO_DISPLAY_SECONDS}
        transformSinglePointToBar
      />
    );
  },
  (prevProps, nextProps) => {
    if (
      prevProps.releases !== nextProps.releases &&
      !nextProps.reloading &&
      !prevProps.reloading
    ) {
      return false;
    }
    if (prevProps.reloading && !nextProps.reloading) {
      return false;
    }
    return prevProps.timeSeries === nextProps.timeSeries;
  }
);
