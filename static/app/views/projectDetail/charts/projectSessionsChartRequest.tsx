import {useEffect, useEffectEvent, useMemo, useState} from 'react';
import type {Theme} from '@emotion/react';
import {useTheme} from '@emotion/react';
import {skipToken, useQuery} from '@tanstack/react-query';
import type {LineSeriesOption} from 'echarts';

import {toast} from '@sentry/scraps/toast';

import {shouldFetchPreviousPeriod} from 'sentry/components/charts/utils';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Series} from 'sentry/types/echarts';
import type {Organization, SessionApiResponse} from 'sentry/types/organization';
import {SessionFieldWithOperation, SessionStatus} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getPeriod} from 'sentry/utils/duration/getPeriod';
import {
  filterSessionsInTimeWindow,
  getCount,
  getCountSeries,
  getSessionsInterval,
  initSessionsChart,
} from 'sentry/utils/sessions';
import {getCrashFreePercent} from 'sentry/views/explore/releases/utils';
import {DisplayModes} from 'sentry/views/projectDetail/displayModes';

type ProjectSessionsChartRequestRenderProps = {
  errored: boolean;
  loading: boolean;
  previousTimeseriesData: Series | null;
  reloading: boolean;
  timeseriesData: Series[];
  totalSessions: number | null;
  additionalSeries?: LineSeriesOption[];
};

export type ProjectSessionsChartRequestProps = {
  children: (renderProps: ProjectSessionsChartRequestRenderProps) => React.ReactNode;
  displayMode:
    | DisplayModes.SESSIONS
    | DisplayModes.STABILITY
    | DisplayModes.STABILITY_USERS
    // ANR is handled by the ProjectSessionsAnrRequest component
    | DisplayModes.ANR_RATE
    | DisplayModes.FOREGROUND_ANR_RATE;
  onTotalValuesChange: (value: number | null) => void;
  organization: Organization;
  selection: PageFilters;
  disablePrevious?: boolean;
  query?: string;
};

type ChartData = {
  previousTimeseriesData: Series | null;
  timeseriesData: Series[];
  totalCount: number;
};

function getField(displayMode: ProjectSessionsChartRequestProps['displayMode']) {
  switch (displayMode) {
    case DisplayModes.STABILITY_USERS:
      return SessionFieldWithOperation.CRASH_FREE_RATE_USERS;
    case DisplayModes.STABILITY:
      return SessionFieldWithOperation.CRASH_FREE_RATE_SESSIONS;
    default:
      return SessionFieldWithOperation.SESSIONS;
  }
}

function transformCrashFreeData(
  responseData: SessionApiResponse,
  totalCountResponse: SessionApiResponse,
  {
    displayMode,
    fetchedWithPrevious,
    theme,
  }: {
    displayMode: ProjectSessionsChartRequestProps['displayMode'];
    fetchedWithPrevious: boolean;
    theme: Theme;
  }
): ChartData {
  const field = getField(displayMode);

  // Take the floor just in case, but data should always be divisible by 2
  const dataMiddleIndex = Math.floor(responseData.intervals.length / 2);

  // TODO(project-details): refactor this to avoid duplication as we add more session charts
  const timeseriesData = [
    {
      seriesName: t('This Period'),
      color: theme.colors.green400,
      data: responseData.intervals
        .slice(fetchedWithPrevious ? dataMiddleIndex : 0)
        .map((interval, i) => {
          const crashedSessionsPercent =
            responseData.groups[0]?.series[field]!.slice(
              fetchedWithPrevious ? dataMiddleIndex : 0
            )[i]! * 100;

          return {name: interval, value: getCrashFreePercent(crashedSessionsPercent)};
        }),
    },
  ] as Series[]; // TODO(project-detail): Change SeriesDataUnit value to support null

  const previousTimeseriesData = fetchedWithPrevious
    ? ({
        seriesName: t('Previous Period'),
        data: responseData.intervals.slice(0, dataMiddleIndex).map((_interval, i) => {
          const crashedSessionsPercent =
            responseData.groups[0]?.series[field]!.slice(0, dataMiddleIndex)[i]! * 100;

          return {
            name: responseData.intervals[i + dataMiddleIndex],
            value: getCrashFreePercent(crashedSessionsPercent),
          };
        }),
      } as Series) // TODO(project-detail): Change SeriesDataUnit value to support null
    : null;

  const totalCount =
    totalCountResponse.groups[0]!.totals[
      displayMode === DisplayModes.STABILITY_USERS
        ? SessionFieldWithOperation.USERS
        : SessionFieldWithOperation.SESSIONS
    ]!;

  return {timeseriesData, totalCount, previousTimeseriesData};
}

function transformSessionCountData(
  responseData: SessionApiResponse,
  theme: Theme
): ChartData {
  const sessionsChart = initSessionsChart(theme);
  const {intervals, groups} = responseData;

  const totalSessions = getCount(responseData.groups, SessionFieldWithOperation.SESSIONS);

  const chartData = [
    {
      ...sessionsChart[SessionStatus.HEALTHY],
      data: getCountSeries(
        SessionFieldWithOperation.SESSIONS,
        groups.find(g => g.by['session.status'] === SessionStatus.HEALTHY),
        intervals
      ),
    },
    {
      ...sessionsChart[SessionStatus.ERRORED],
      data: getCountSeries(
        SessionFieldWithOperation.SESSIONS,
        groups.find(g => g.by['session.status'] === SessionStatus.ERRORED),
        intervals
      ),
    },
    {
      ...sessionsChart[SessionStatus.UNHANDLED],
      data: getCountSeries(
        SessionFieldWithOperation.SESSIONS,
        groups.find(g => g.by['session.status'] === SessionStatus.UNHANDLED),
        intervals
      ),
    },
    {
      ...sessionsChart[SessionStatus.ABNORMAL],
      data: getCountSeries(
        SessionFieldWithOperation.SESSIONS,
        groups.find(g => g.by['session.status'] === SessionStatus.ABNORMAL),
        intervals
      ),
    },
    {
      ...sessionsChart[SessionStatus.CRASHED],
      data: getCountSeries(
        SessionFieldWithOperation.SESSIONS,
        groups.find(g => g.by['session.status'] === SessionStatus.CRASHED),
        intervals
      ),
    },
  ];

  return {
    timeseriesData: chartData,
    previousTimeseriesData: null,
    totalCount: totalSessions,
  };
}

export function ProjectSessionsChartRequest({
  children,
  disablePrevious,
  displayMode,
  onTotalValuesChange,
  organization,
  query,
  selection,
}: ProjectSessionsChartRequestProps) {
  const theme = useTheme();
  const {datetime, projects, environments: environment} = selection;
  const isCrashFreeRate =
    displayMode === DisplayModes.STABILITY ||
    displayMode === DisplayModes.STABILITY_USERS;
  const shouldFetchWithPrevious =
    !disablePrevious &&
    shouldFetchPreviousPeriod({
      start: datetime.start,
      end: datetime.end,
      period: datetime.period,
    });

  const baseParams = {
    field: getField(displayMode),
    groupBy: isCrashFreeRate ? undefined : 'session.status',
    interval: getSessionsInterval(datetime),
    project: projects[0],
    environment,
    query,
  };
  const queryParams: Record<string, any> = shouldFetchWithPrevious
    ? {
        ...baseParams,
        statsPeriod: getPeriod(
          {period: datetime.period, start: undefined, end: undefined},
          {shouldDoublePeriod: true}
        ).statsPeriod,
      }
    : {...baseParams, ...normalizeDateTimeParams(datetime)};

  const {data: sessionsData, isError: isSessionsError} = useQuery(
    apiOptions.as<SessionApiResponse>()(
      '/organizations/$organizationIdOrSlug/sessions/',
      {path: {organizationIdOrSlug: organization.slug}, query: queryParams, staleTime: 0}
    )
  );

  const {data: totalCountData, isError: isTotalCountError} = useQuery(
    apiOptions.as<SessionApiResponse>()(
      '/organizations/$organizationIdOrSlug/sessions/',
      {
        path: isCrashFreeRate ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {
          ...queryParams,
          field:
            displayMode === DisplayModes.STABILITY_USERS
              ? SessionFieldWithOperation.USERS
              : SessionFieldWithOperation.SESSIONS,
          groupBy: undefined,
          ...(shouldFetchWithPrevious ? {statsPeriod: datetime.period} : {}),
        },
        staleTime: 0,
      }
    )
  );

  const {start, end} = queryParams;
  const transformed = useMemo(() => {
    if (!sessionsData || (isCrashFreeRate && !totalCountData)) {
      return null;
    }

    try {
      const filteredResponse = filterSessionsInTimeWindow(sessionsData, start, end);
      return {
        chartData:
          displayMode === DisplayModes.SESSIONS
            ? transformSessionCountData(filteredResponse, theme)
            : transformCrashFreeData(filteredResponse, totalCountData!, {
                displayMode,
                fetchedWithPrevious: shouldFetchWithPrevious,
                theme,
              }),
      };
    } catch {
      return {chartData: null};
    }
  }, [
    displayMode,
    end,
    isCrashFreeRate,
    sessionsData,
    shouldFetchWithPrevious,
    start,
    theme,
    totalCountData,
  ]);

  const freshChartData = transformed?.chartData ?? null;
  const errored =
    isSessionsError || isTotalCountError || (transformed !== null && !freshChartData);

  // Not keepPreviousData: it would transform the old response with the new display mode and period
  const [shownChartData, setShownChartData] = useState<ChartData | null>(null);
  if (errored) {
    if (shownChartData) {
      setShownChartData(null);
    }
  } else if (freshChartData && freshChartData !== shownChartData) {
    setShownChartData(freshChartData);
  }

  const reportTotal = useEffectEvent(onTotalValuesChange);
  useEffect(() => {
    if (freshChartData) {
      reportTotal(freshChartData.totalCount);
    }
  }, [freshChartData]);

  useEffect(() => {
    if (errored) {
      toast.error(t('Error loading chart data'));
    }
  }, [errored]);

  return children({
    loading: shownChartData === null,
    reloading: shownChartData !== null && shownChartData !== freshChartData,
    errored,
    totalSessions: shownChartData?.totalCount ?? null,
    previousTimeseriesData: shownChartData?.previousTimeseriesData ?? null,
    timeseriesData: shownChartData?.timeseriesData ?? [],
  });
}
