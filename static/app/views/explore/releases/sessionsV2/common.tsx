import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {getSessionsPathname} from 'sentry/views/explore/sessions/urls';
import {getUsersPathname} from 'sentry/views/explore/users/common';

import {rateDelta} from './api';

/**
 * Changes smaller than this, in percentage points, are shown as unchanged.
 */
const DELTA_NOISE_POINTS = 0.05;

export function formatRate(value: number | null | undefined) {
  return typeof value === 'number' ? formatPercentage(value, 1) : '—';
}

/**
 * A rate's change against the previous release, in percentage points. A rise
 * is good for healthy and crash-free rates (`higherIsBetter`) and bad for
 * marker and classifier rates.
 */
export function RateDelta({
  current,
  previous,
  previousRelease,
  higherIsBetter,
}: {
  current: number | null;
  higherIsBetter: boolean;
  previous: number | null | undefined;
  previousRelease: string | undefined;
}) {
  const delta = rateDelta(current, previous);
  if (delta === null || previousRelease === undefined) {
    return null;
  }
  const flat = Math.abs(delta) < DELTA_NOISE_POINTS;
  const better = higherIsBetter ? delta > 0 : delta < 0;
  const variant = flat ? 'muted' : better ? 'success' : 'danger';
  const text = flat
    ? t('±0 pts')
    : `${delta > 0 ? '+' : '−'}${Math.abs(delta).toFixed(1)} pts`;
  return (
    <InfoText
      title={t(
        '%s in %s, compared with this release',
        formatRate(previous),
        previousRelease
      )}
      size="xs"
      variant={variant}
      tabular
      wrap="nowrap"
    >
      {text}
    </InfoText>
  );
}

export function RateWithDelta({
  current,
  previous,
  previousRelease,
  higherIsBetter,
}: {
  current: number | null;
  higherIsBetter: boolean;
  previous: number | null | undefined;
  previousRelease: string | undefined;
}) {
  return (
    <Flex align="baseline" gap="sm">
      <Text tabular wrap="nowrap">
        {formatRate(current)}
      </Text>
      <RateDelta
        current={current}
        previous={previous}
        previousRelease={previousRelease}
        higherIsBetter={higherIsBetter}
      />
    </Flex>
  );
}

function releaseQuery(release: string, extra?: string) {
  const search = new MutableSearch('');
  search.addFilterValue('release', release);
  return [search.formatString(), extra].filter(Boolean).join(' ');
}

/**
 * The one Sessions view, filtered to the release.
 */
export function getReleaseSessionsTarget(
  organizationSlug: string,
  release: string,
  {
    projectId,
    groupBy,
    extraQuery,
    table,
  }: {extraQuery?: string; groupBy?: string; projectId?: number; table?: string} = {}
) {
  return {
    pathname: getSessionsPathname(organizationSlug),
    query: {
      query: releaseQuery(release, extraQuery),
      project: projectId === undefined ? undefined : String(projectId),
      groupBy,
      table,
    },
  };
}

/**
 * The Users page, filtered to the users with a session on the release.
 */
export function getReleaseUsersTarget(
  organizationSlug: string,
  release: string,
  projectId?: number
) {
  return {
    pathname: getUsersPathname(organizationSlug),
    query: {
      query: releaseQuery(release),
      project: projectId === undefined ? undefined : String(projectId),
    },
  };
}

export const SESSION_REGRESSION_ISSUE_TYPE = 'session_health_regression';

/**
 * The session-health issues the detector opened for the release.
 */
export function getReleaseSessionIssuesTarget(
  organizationSlug: string,
  release: string,
  projectId?: number
) {
  return {
    pathname: normalizeUrl(`/organizations/${organizationSlug}/issues/`),
    query: {
      query: `issue.type:${SESSION_REGRESSION_ISSUE_TYPE} ${releaseQuery(release)}`,
      project: projectId === undefined ? undefined : String(projectId),
      statsPeriod: '30d',
    },
  };
}
