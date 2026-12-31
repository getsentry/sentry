import {useEffect} from 'react';
import {useQueries} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {useQueryStates} from 'nuqs';

import {toast} from '@sentry/scraps/toast';

import type {DateTimeObject} from 'sentry/components/charts/utils';
import {
  getDiffInMinutes,
  ONE_WEEK,
  TWENTY_FOUR_HOURS,
  TWO_WEEKS,
} from 'sentry/components/charts/utils';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Organization, SessionApiResponse} from 'sentry/types/organization';
import {SessionFieldWithOperation, SessionStatus} from 'sentry/types/organization';
import {HealthStatsPeriodOption} from 'sentry/types/release';
import {percent} from 'sentry/utils';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import {getCrashFreePercent} from 'sentry/views/explore/releases/utils';

import {ReleasesDisplayOption} from './releasesDisplayOptions';

function getInterval(datetimeObj: DateTimeObject) {
  const diffInMinutes = getDiffInMinutes(datetimeObj);

  if (diffInMinutes >= TWO_WEEKS) {
    return '1d';
  }
  if (diffInMinutes >= ONE_WEEK) {
    return '6h';
  }

  if (diffInMinutes > TWENTY_FOUR_HOURS) {
    return '4h';
  }

  // TODO(sessions): sub-hour session resolution is still not possible
  return '1h';
}
function reduceTimeSeriesGroups(
  acc: number[],
  group: SessionApiResponse['groups'][number],
  field: 'count_unique(user)' | 'sum(session)'
) {
  group.series[field]?.forEach(
    (value, index) => (acc[index] = (acc[index] ?? 0) + value)
  );

  return acc;
}

export function sessionDisplayToField(display: ReleasesDisplayOption) {
  switch (display) {
    case ReleasesDisplayOption.USERS:
      return SessionFieldWithOperation.USERS;
    case ReleasesDisplayOption.SESSIONS:
    default:
      return SessionFieldWithOperation.SESSIONS;
  }
}

type HealthQueryData = {
  statusCountByProjectInPeriod: SessionApiResponse | undefined;
  statusCountByReleaseInPeriod: SessionApiResponse | undefined;
  totalCountByProjectIn24h: SessionApiResponse | undefined;
  totalCountByProjectInPeriod: SessionApiResponse | undefined;
  totalCountByReleaseIn24h: SessionApiResponse | undefined;
  totalCountByReleaseInPeriod: SessionApiResponse | undefined;
};

function makeHealthData(
  {
    statusCountByProjectInPeriod,
    statusCountByReleaseInPeriod,
    totalCountByProjectIn24h,
    totalCountByProjectInPeriod,
    totalCountByReleaseIn24h,
    totalCountByReleaseInPeriod,
  }: HealthQueryData,
  healthStatsPeriod: HealthStatsPeriodOption | undefined
) {
  // TODO(sessions): investigate if this needs to be optimized to lower O(n) complexity
  const getCrashCount = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const field = sessionDisplayToField(display);

    return statusCountByReleaseInPeriod?.groups.find(
      ({by}) =>
        by.release === version &&
        by.project === project &&
        by['session.status'] === 'crashed'
    )?.totals[field];
  };

  // The sessions API counts unhandled sessions under errored as well, so the
  // unhandled group is left out rather than counted a second time. If the API
  // stops counting them under errored (as the closed #135446 did), remove this
  // filter or the totals come out too low.
  const getTotalCount = (
    version: string,
    project: number,
    field: SessionFieldWithOperation
  ) =>
    statusCountByReleaseInPeriod?.groups
      .filter(
        ({by}) =>
          by.release === version &&
          by.project === project &&
          by['session.status'] !== SessionStatus.UNHANDLED
      )
      ?.reduce((acc, group) => acc + group.totals[field]!, 0);

  const getSessionCount = (version: string, project: number) =>
    getTotalCount(version, project, SessionFieldWithOperation.SESSIONS);

  const getCrashFreeRate = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const totalCount = getTotalCount(version, project, sessionDisplayToField(display));

    const crashedCount = getCrashCount(version, project, display);

    return !defined(totalCount) || totalCount === 0
      ? null
      : getCrashFreePercent(100 - percent(crashedCount ?? 0, totalCount ?? 0));
  };

  const get24hCountByRelease = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const field = sessionDisplayToField(display);

    return totalCountByReleaseIn24h?.groups
      .filter(({by}) => by.release === version && by.project === project)
      ?.reduce((acc, group) => acc + group.totals[field]!, 0);
  };

  const getPeriodCountByRelease = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const field = sessionDisplayToField(display);

    return totalCountByReleaseInPeriod?.groups
      .filter(({by}) => by.release === version && by.project === project)
      ?.reduce((acc, group) => acc + group.totals[field]!, 0);
  };

  const get24hCountByProject = (project: number, display: ReleasesDisplayOption) => {
    const field = sessionDisplayToField(display);

    return totalCountByProjectIn24h?.groups
      .filter(({by}) => by.project === project)
      ?.reduce((acc, group) => acc + group.totals[field]!, 0);
  };

  const getPeriodCountByProject = (project: number, display: ReleasesDisplayOption) => {
    const field = sessionDisplayToField(display);

    return totalCountByProjectInPeriod?.groups
      .filter(({by}) => by.project === project)
      ?.reduce((acc, group) => acc + group.totals[field]!, 0);
  };

  const get24hTimeSeries = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const field = sessionDisplayToField(display);

    const intervals = totalCountByProjectIn24h?.intervals ?? [];

    const projectData = totalCountByProjectIn24h?.groups.find(
      ({by}) => by.project === project
    )?.series[field];

    const releaseData = totalCountByReleaseIn24h?.groups.find(
      ({by}) => by.project === project && by.release === version
    )?.series[field];

    return [
      {
        seriesName: t('This Release'),
        data: intervals?.map((interval, index) => ({
          name: moment(interval).valueOf(),
          value: releaseData?.[index] ?? 0,
        })),
      },
      {
        seriesName: t('Total Project'),
        data: intervals?.map((interval, index) => ({
          name: moment(interval).valueOf(),
          value: projectData?.[index] ?? 0,
        })),
        z: 0,
      },
    ];
  };

  const getPeriodTimeSeries = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const field = sessionDisplayToField(display);

    const intervals = statusCountByProjectInPeriod?.intervals ?? [];

    const projectData = statusCountByProjectInPeriod?.groups
      .filter(({by}) => by.project === project)
      ?.reduce<number[]>((acc, group) => reduceTimeSeriesGroups(acc, group, field), []);

    const releaseData = statusCountByReleaseInPeriod?.groups
      .filter(({by}) => by.project === project && by.release === version)
      ?.reduce<number[]>((acc, group) => reduceTimeSeriesGroups(acc, group, field), []);

    return [
      {
        seriesName: t('This Release'),
        data: intervals?.map((interval, index) => ({
          name: moment(interval).valueOf(),
          value: releaseData?.[index] ?? 0,
        })),
      },
      {
        seriesName: t('Total Project'),
        data: intervals?.map((interval, index) => ({
          name: moment(interval).valueOf(),
          value: projectData?.[index] ?? 0,
        })),
        z: 0,
      },
    ];
  };

  const getTimeSeries = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    if (healthStatsPeriod === HealthStatsPeriodOption.AUTO) {
      return getPeriodTimeSeries(version, project, display);
    }

    return get24hTimeSeries(version, project, display);
  };

  const getAdoption = (
    version: string,
    project: number,
    display: ReleasesDisplayOption
  ) => {
    const isAuto = healthStatsPeriod === HealthStatsPeriodOption.AUTO;
    const countByRelease = (isAuto ? getPeriodCountByRelease : get24hCountByRelease)(
      version,
      project,
      display
    );
    const countByProject = (isAuto ? getPeriodCountByProject : get24hCountByProject)(
      project,
      display
    );

    return defined(countByRelease) && defined(countByProject)
      ? percent(countByRelease, countByProject)
      : undefined;
  };

  return {
    getCrashCount,
    getSessionCount,
    getCrashFreeRate,
    get24hCountByRelease,
    get24hCountByProject,
    getTimeSeries,
    getAdoption,
  };
}

function getErrorMessage(error: Error) {
  const detail = error instanceof RequestError ? error.responseJSON?.detail : undefined;
  return typeof detail === 'string' ? detail : t('Error loading health data');
}

export type ReleasesRequestRenderProps = {
  errored: boolean;
  getHealthData: ReturnType<typeof makeHealthData>;
  isHealthLoading: boolean;
};

type Props = {
  children: (renderProps: ReleasesRequestRenderProps) => React.ReactNode;
  display: ReleasesDisplayOption[];
  organization: Organization;
  releases: string[];
  selection: PageFilters;
  healthStatsPeriod?: HealthStatsPeriodOption;
  releasesReloading?: boolean;
};

export function ReleasesRequest({
  children,
  display,
  organization,
  releases,
  selection,
  healthStatsPeriod,
  releasesReloading,
}: Props) {
  const [pageFilterQuery] = useQueryStates(pageFilterParsers);

  const baseQueryParams = {
    query: new MutableSearch(
      releases.reduce<string[]>((acc, release, index, allReleases) => {
        acc.push(`release:"${release}"`);
        if (index < allReleases.length - 1) {
          acc.push('OR');
        }

        return acc;
      }, [])
    ).formatString(),
    interval: getInterval(selection.datetime),
    ...normalizeDateTimeParams(pageFilterQuery),
  };
  const displayFields = display.map(d => sessionDisplayToField(d));

  const sessionsOptions = (query: Record<string, unknown>) => ({
    ...apiOptions.as<SessionApiResponse>()(
      '/organizations/$organizationIdOrSlug/sessions/',
      {path: {organizationIdOrSlug: organization.slug}, query, staleTime: 0}
    ),
    // Wait for the release list to finish reloading, so we don't fetch health
    // data for releases that are about to be replaced. skipToken would change
    // the query key and drop the data that is on screen during the reload.
    enabled: !releasesReloading,
  });

  // `combine` reads the results by position, so keep both in the same order
  const {errorMessage, getHealthData, isPending} = useQueries({
    queries: [
      // Used to calculate crash free rate, count histogram (This Release series), and crash count
      sessionsOptions({
        ...baseQueryParams,
        // this request needs to be fired for sessions in both display options (because of crash count), removing potential sum(session) duplicated with Set
        field: [...new Set([...displayFields, 'sum(session)'])],
        groupBy: ['project', 'release', 'session.status'],
      }),
      // Used to calculate adoption, and count histogram (This Release series)
      sessionsOptions({
        ...baseQueryParams,
        field: displayFields,
        groupBy: ['project', 'release'],
        interval: '1h',
        statsPeriod: '24h',
      }),
      // Used to calculate adoption, and count histogram (Total Project series)
      sessionsOptions({
        ...baseQueryParams,
        query: undefined,
        field: displayFields,
        groupBy: ['project'],
        interval: '1h',
        statsPeriod: '24h',
      }),
      ...(healthStatsPeriod === HealthStatsPeriodOption.AUTO
        ? [
            // Used to calculate count histogram (Total Project series)
            sessionsOptions({
              ...baseQueryParams,
              query: undefined,
              field: [...new Set([...displayFields, 'sum(session)'])],
              groupBy: ['project', 'session.status'],
            }),
            sessionsOptions({
              ...baseQueryParams,
              field: displayFields,
              groupBy: ['project', 'release'],
            }),
            sessionsOptions({
              ...baseQueryParams,
              query: undefined,
              field: displayFields,
              groupBy: ['project'],
            }),
          ]
        : []),
    ],
    combine: results => {
      const [
        statusCountByReleaseInPeriod,
        totalCountByReleaseIn24h,
        totalCountByProjectIn24h,
        statusCountByProjectInPeriod,
        totalCountByReleaseInPeriod,
        totalCountByProjectInPeriod,
      ] = results.map(result => result.data);
      const error = results.find(result => result.isError)?.error;

      return {
        errorMessage: error ? getErrorMessage(error) : undefined,
        isPending: results.some(result => result.isPending),
        getHealthData: makeHealthData(
          {
            statusCountByReleaseInPeriod,
            totalCountByReleaseIn24h,
            totalCountByProjectIn24h,
            statusCountByProjectInPeriod,
            totalCountByReleaseInPeriod,
            totalCountByProjectInPeriod,
          },
          healthStatsPeriod
        ),
      };
    },
  });
  const errored = defined(errorMessage);

  useEffect(() => {
    if (errorMessage) {
      toast.error(errorMessage);
    }
  }, [errorMessage]);

  return children({isHealthLoading: !errored && isPending, errored, getHealthData});
}
