import {useCallback} from 'react';
import type {Theme} from '@emotion/react';
import type {Location} from 'history';
import isEqual from 'lodash/isEqual';
import moment from 'moment-timezone';
import {parseAsString, useQueryStates} from 'nuqs';

import {markLine} from 'sentry/components/charts/components/markLine';
import {URL_PARAM} from 'sentry/components/pageFilters/constants';
import {parseStatsPeriod} from 'sentry/components/timeRangeSelector/utils';
import {t} from 'sentry/locale';
import type {Series} from 'sentry/types/echarts';
import type {Commit, CommitFile, FilesByRepository} from 'sentry/types/integrations';
import type {ReleaseProject, ReleaseWithHealth} from 'sentry/types/release';
import {ReleaseComparisonChartType} from 'sentry/types/release';
import {getUtcDateString} from 'sentry/utils/dates';
import {pick} from 'sentry/utils/object/pick';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import {loadQueryParamsFromLocation} from 'sentry/utils/url/queryParamsFromLocation';
import {
  getReleaseBounds,
  getReleaseParams,
  isMobileRelease,
} from 'sentry/views/explore/releases/utils';
import {
  commonTermsDescription,
  SessionTerm,
} from 'sentry/views/explore/releases/utils/sessionTerm';

type CommitsByRepository = Record<string, Commit[]>;

const pageDateParsers = {
  pageEnd: parseAsString,
  pageStart: parseAsString,
  pageStatsPeriod: parseAsString,
};

export function useReleasePageDateZoom() {
  const [pageDate, setPageDate] = useQueryStates(pageDateParsers, {history: 'push'});

  return useCallback(
    ({start, end}: {end: number; start: number}) => {
      const newPageDate = {
        pageEnd: getUtcDateString(end),
        pageStart: getUtcDateString(start),
        pageStatsPeriod: null,
      };

      // nuqs pushes a history entry even when the values are unchanged.
      if (!isEqual(newPageDate, pageDate)) {
        setPageDate(newPageDate);
      }
    },
    [pageDate, setPageDate]
  );
}

/**
 * Convert list of individual file changes into a per-file summary grouped by repository
 */
export function getFilesByRepository(fileList: CommitFile[]) {
  return fileList.reduce<FilesByRepository>((filesByRepository, file) => {
    const {filename, repoName, author, type} = file;

    if (!Object.hasOwn(filesByRepository, repoName)) {
      filesByRepository[repoName] = {};
    }

    if (!Object.hasOwn(filesByRepository[repoName]!, filename)) {
      filesByRepository[repoName]![filename] = {authors: {}, types: new Set()};
    }

    if (author.email) {
      filesByRepository[repoName]![filename]!.authors![author.email] = author;
    }

    filesByRepository[repoName]![filename]!.types!.add(type);

    return filesByRepository;
  }, {});
}

/**
 * Convert list of individual commits into a summary grouped by repository
 */
export function getCommitsByRepository(commitList: Commit[]): CommitsByRepository {
  return commitList.reduce<CommitsByRepository>((commitsByRepository, commit) => {
    const repositoryName = commit.repository?.name ?? t('unknown');

    if (!Object.hasOwn(commitsByRepository, repositoryName)) {
      commitsByRepository[repositoryName] = [];
    }

    commitsByRepository[repositoryName]!.push(commit);

    return commitsByRepository;
  }, {});
}

/**
 * Get request query according to the url params and active repository
 */

type GetQueryProps = {location: Location};

export function getQuery({location}: GetQueryProps) {
  const query = {...pick(location.query, Object.values(URL_PARAM)), per_page: 40};

  return query;
}

export function getReposToRender(repos: string[]) {
  return repos;
}

export const releaseComparisonChartLabels = {
  [ReleaseComparisonChartType.CRASH_FREE_SESSIONS]: t('Crash Free Session Rate'),
  [ReleaseComparisonChartType.HEALTHY_SESSIONS]: t('Healthy'),
  [ReleaseComparisonChartType.ABNORMAL_SESSIONS]: t('Abnormal'),
  [ReleaseComparisonChartType.ERRORED_SESSIONS]: t('Errored'),
  [ReleaseComparisonChartType.UNHANDLED_SESSIONS]: t('Unhandled'),
  [ReleaseComparisonChartType.CRASHED_SESSIONS]: t('Crashed Session Rate'),
  [ReleaseComparisonChartType.CRASH_FREE_USERS]: t('Crash Free User Rate'),
  [ReleaseComparisonChartType.HEALTHY_USERS]: t('Healthy'),
  [ReleaseComparisonChartType.ABNORMAL_USERS]: t('Abnormal'),
  [ReleaseComparisonChartType.ERRORED_USERS]: t('Errored'),
  [ReleaseComparisonChartType.UNHANDLED_USERS]: t('Unhandled'),
  [ReleaseComparisonChartType.CRASHED_USERS]: t('Crashed User Rate'),
  [ReleaseComparisonChartType.SESSION_COUNT]: t('Session Count'),
  [ReleaseComparisonChartType.USER_COUNT]: t('User Count'),
  [ReleaseComparisonChartType.ERROR_COUNT]: t('Error Count'),
  [ReleaseComparisonChartType.TRANSACTION_COUNT]: t('Transaction Count'),
  [ReleaseComparisonChartType.FAILURE_RATE]: t('Failure Rate'),
};

export const releaseComparisonChartTitles = {
  [ReleaseComparisonChartType.CRASH_FREE_SESSIONS]: t('Crash Free Session Rate'),
  [ReleaseComparisonChartType.HEALTHY_SESSIONS]: t('Healthy Session Rate'),
  [ReleaseComparisonChartType.ABNORMAL_SESSIONS]: t('Abnormal Session Rate'),
  [ReleaseComparisonChartType.ERRORED_SESSIONS]: t('Errored Session Rate'),
  [ReleaseComparisonChartType.UNHANDLED_SESSIONS]: t('Unhandled Session Rate'),
  [ReleaseComparisonChartType.CRASHED_SESSIONS]: t('Crashed Session Rate'),
  [ReleaseComparisonChartType.CRASH_FREE_USERS]: t('Crash Free User Rate'),
  [ReleaseComparisonChartType.HEALTHY_USERS]: t('Healthy User Rate'),
  [ReleaseComparisonChartType.ABNORMAL_USERS]: t('Abnormal User Rate'),
  [ReleaseComparisonChartType.ERRORED_USERS]: t('Errored User Rate'),
  [ReleaseComparisonChartType.UNHANDLED_USERS]: t('Unhandled User Rate'),
  [ReleaseComparisonChartType.CRASHED_USERS]: t('Crashed User Rate'),
  [ReleaseComparisonChartType.SESSION_COUNT]: t('Session Count'),
  [ReleaseComparisonChartType.USER_COUNT]: t('User Count'),
  [ReleaseComparisonChartType.ERROR_COUNT]: t('Error Count'),
  [ReleaseComparisonChartType.TRANSACTION_COUNT]: t('Transaction Count'),
  [ReleaseComparisonChartType.FAILURE_RATE]: t('Failure Rate'),
};

export const releaseComparisonChartHelp: Partial<
  Record<ReleaseComparisonChartType, string>
> = {
  [ReleaseComparisonChartType.CRASH_FREE_SESSIONS]:
    commonTermsDescription[SessionTerm.CRASH_FREE_SESSIONS],
  [ReleaseComparisonChartType.CRASH_FREE_USERS]:
    commonTermsDescription[SessionTerm.CRASH_FREE_USERS],
  [ReleaseComparisonChartType.SESSION_COUNT]: t(
    'The number of sessions in a given period.'
  ),
  [ReleaseComparisonChartType.USER_COUNT]: t('The number of users in a given period.'),
};

type GenerateReleaseMarklineOptions = {axisIndex?: number; hideLabel?: boolean};

function generateReleaseMarkLine(
  title: string,
  position: number,
  theme: Theme,
  options?: GenerateReleaseMarklineOptions
) {
  const {hideLabel, axisIndex} = options || {};

  return {
    seriesName: title,
    type: 'line',
    data: [{name: position, value: null as any}], // TODO(ts): echart types
    yAxisIndex: axisIndex ?? undefined,
    xAxisIndex: axisIndex ?? undefined,
    color: theme.colors.gray400,
    markLine: markLine({
      silent: true,
      lineStyle: {color: theme.colors.gray400, type: 'solid'},
      label: {
        position: 'insideEndBottom',
        formatter: hideLabel ? '' : title,
        fontFamily: 'Rubik',
        fontSize: 14,
        color: theme.tokens.content.secondary,
        backgroundColor: theme.tokens.background.secondary,
      },
      data: [{xAxis: position}],
    }),
  };
}

export const releaseMarkLinesLabels = {
  created: t('Release Created'),
  adopted: t('Adopted'),
  unadopted: t('Replaced'),
};

export function generateReleaseMarkLines(
  release: ReleaseWithHealth,
  project: ReleaseProject,
  theme: Theme,
  location: Location,
  options?: GenerateReleaseMarklineOptions
) {
  const markLines: Series[] = [];
  const adoptionStages = release.adoptionStages?.[project.slug];
  const {environment, pageStart, pageEnd, pageStatsPeriod} = loadQueryParamsFromLocation(
    {
      environment: parseAsStringArray,
      pageStart: parseAsString,
      pageEnd: parseAsString,
      pageStatsPeriod: parseAsString,
    },
    location
  );
  const isSingleEnv = environment.length === 1;
  const releaseBounds = getReleaseBounds(release);
  const {statsPeriod, ...releaseParamsRest} = getReleaseParams({location, releaseBounds});
  let {start, end} = releaseParamsRest;
  const isDefaultPeriod = !(pageStart || pageEnd || pageStatsPeriod);

  if (statsPeriod) {
    const parsedStatsPeriod = parseStatsPeriod(statsPeriod, null);
    start = parsedStatsPeriod.start;
    end = parsedStatsPeriod.end;
  }

  const releaseCreated = moment(release.dateCreated).startOf('minute');
  if (
    releaseCreated.isBetween(start, end) ||
    (isDefaultPeriod && releaseBounds.type === 'normal')
  ) {
    markLines.push(
      generateReleaseMarkLine(
        releaseMarkLinesLabels.created,
        releaseCreated.valueOf(),
        theme,
        options
      )
    );
  }

  if (!isSingleEnv || !isMobileRelease(project.platform)) {
    // for now want to show marklines only on mobile platforms with single environment selected
    return markLines;
  }

  const releaseAdopted = adoptionStages?.adopted
    ? moment(adoptionStages.adopted)
    : undefined;
  if (releaseAdopted?.isBetween(start, end)) {
    markLines.push(
      generateReleaseMarkLine(
        releaseMarkLinesLabels.adopted,
        releaseAdopted.valueOf(),
        theme,
        options
      )
    );
  }

  const releaseReplaced = adoptionStages?.unadopted
    ? moment(adoptionStages.unadopted)
    : undefined;
  if (releaseReplaced?.isBetween(start, end)) {
    markLines.push(
      generateReleaseMarkLine(
        releaseMarkLinesLabels.unadopted,
        releaseReplaced.valueOf(),
        theme,
        options
      )
    );
  }

  return markLines;
}
