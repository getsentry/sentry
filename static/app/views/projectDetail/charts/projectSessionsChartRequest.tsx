import {useEffect, useMemo, useState} from 'react';
import type {Theme} from '@emotion/react';
import {useTheme} from '@emotion/react';
import {skipToken, useQuery} from '@tanstack/react-query';
import type {LineSeriesOption} from 'echarts';

import {toast} from '@sentry/scraps/toast';

import type {Client} from 'sentry/api';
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
  api: Client;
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

function transformData(
  responseData: SessionApiResponse,
  totalCountResponse: SessionApiResponse | undefined,
  {
    displayMode,
    fetchedWithPrevious,
    theme,
  }: {
    displayMode: ProjectSessionsChartRequestProps['displayMode'];
    fetchedWithPrevious: boolean;
    theme: Theme;
  }
) {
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
    totalCountResponse?.groups[0]!.totals[
      displayMode === DisplayModes.STABILITY_USERS
        ? SessionFieldWithOperation.USERS
        : SessionFieldWithOperation.SESSIONS
    ];

  return {timeseriesData, totalCount, previousTimeseriesData};
}

function transformSessionCountData(responseData: SessionApiResponse, theme: Theme) {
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
  displayMode,
  onTotalValuesChange,
  organization,
  selection,
  disablePrevious,
  query,
}: ProjectSessionsChartRequestProps) {
  const theme = useTheme();
  const {datetime, projects, environments: environment} = selection;
  const isCrashFreeRate = [DisplayModes.STABILITY, DisplayModes.STABILITY_USERS].includes(
    displayMode
  );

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

  const sessionsQuery = useQuery(
    apiOptions.as<SessionApiResponse>()(
      '/organizations/$organizationIdOrSlug/sessions/',
      {path: {organizationIdOrSlug: organization.slug}, query: queryParams, staleTime: 0}
    )
  );

  // For crash free sessions and users, we need a separate request to get the
  // total count in the period
  const totalCountQuery = useQuery(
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

  const isPending =
    sessionsQuery.isPending || (isCrashFreeRate && totalCountQuery.isPending);
  const isRequestError = sessionsQuery.isError || totalCountQuery.isError;

  const freshResult = useMemo(() => {
    if (isPending || isRequestError || !sessionsQuery.data) {
      return;
    }

    try {
      const filteredResponse = filterSessionsInTimeWindow(
        sessionsQuery.data,
        queryParams.start,
        queryParams.end
      );

      return displayMode === DisplayModes.SESSIONS
        ? transformSessionCountData(filteredResponse, theme)
        : transformData(filteredResponse, totalCountQuery.data, {
            displayMode,
            fetchedWithPrevious: shouldFetchWithPrevious,
            theme,
          });
    } catch {
      return null;
    }
  }, [
    displayMode,
    isPending,
    isRequestError,
    queryParams.end,
    queryParams.start,
    sessionsQuery.data,
    shouldFetchWithPrevious,
    theme,
    totalCountQuery.data,
  ]);

  const errored = isRequestError || freshResult === null;

  // Keep showing the last result while new data loads, and drop it on error
  const [lastResult, setLastResult] = useState<typeof freshResult>(undefined);
  if (freshResult && freshResult !== lastResult) {
    setLastResult(freshResult);
  } else if (errored && lastResult) {
    setLastResult(undefined);
  }

  const result = freshResult ?? (errored ? undefined : lastResult);
  const reloading = !freshResult && !errored && !!lastResult;

  useEffect(() => {
    if (errored) {
      toast.error(t('Error loading chart data'));
    }
  }, [errored]);

  useEffect(() => {
    if (freshResult) {
      onTotalValuesChange(freshResult.totalCount ?? null);
    }
  }, [onTotalValuesChange, freshResult]);

  return children({
    loading: !result,
    reloading,
    errored,
    totalSessions: result?.totalCount ?? null,
    previousTimeseriesData: result?.previousTimeseriesData ?? null,
    timeseriesData: result?.timeseriesData ?? [],
  });
}
