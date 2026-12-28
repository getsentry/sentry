import {useQuery} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

export const SESSIONS_V2_FEATURE = 'sessions-v2';

/**
 * Whether the Releases pages read health from Sessions v2's per-session rows.
 */
export function useHasSessionsV2() {
  const organization = useOrganization();
  return organization.features.includes(SESSIONS_V2_FEATURE);
}

export type MarkerRate = {
  id: string;
  kind: string;
  name: string;
  /** The share of the release's sessions the marker matched. */
  rate: number | null;
};

export type ClassifierRate = {
  attribute: string;
  name: string;
  /** Of the release's sessions the classifier looked at, the share it matched. */
  rate: number | null;
  /** The sessions it looked at. */
  sessions: number;
};

export type ReleaseHealthNumbers = {
  classifiers: ClassifierRate[];
  crashFreeRate: number | null;
  crashFreeUserRate: number | null;
  healthyRate: number | null;
  healthyUserRate: number | null;
  markers: MarkerRate[];
  projectId: number;
  release: string;
  sessions: number;
  users: number;
};

export type ReleaseHealthRow = ReleaseHealthNumbers & {
  /** The release before this one in the project, over the same range. */
  previous: ReleaseHealthNumbers | null;
};

export type AdoptionPoint = {
  adoption: number | null;
  projectSessions: number;
  sessions: number;
  timestamp: number;
  users: number;
};

type DateTimeParams = {
  end?: string | null;
  start?: string | null;
  statsPeriod?: string | null;
  utc?: string | null;
};

type ScopeParams = DateTimeParams & {
  environment?: string[];
  project?: Array<number | string>;
};

/**
 * Each release's health from the session rows, per project, with the release
 * before it. Answers nothing without `organizations:sessions-v2`.
 */
export function useReleasesHealthV2({
  releases,
  params,
  enabled = true,
}: {
  params: ScopeParams;
  releases: string[];
  enabled?: boolean;
}) {
  const organization = useOrganization();
  const hasSessionsV2 = useHasSessionsV2();
  return useQuery({
    ...apiOptions.as<ReleaseHealthRow[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/releases/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {...params, release: releases},
        staleTime: 60_000,
      }
    ),
    enabled: enabled && hasSessionsV2 && releases.length > 0,
  });
}

/**
 * A release's sessions, users and share of the projects' sessions over time.
 */
export function useReleaseAdoptionV2({
  release,
  params,
  enabled = true,
}: {
  params: ScopeParams;
  release: string;
  enabled?: boolean;
}) {
  const organization = useOrganization();
  const hasSessionsV2 = useHasSessionsV2();
  return useQuery({
    ...apiOptions.as<{interval: number; series: AdoptionPoint[]}>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/releases/adoption/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {...params, release},
        staleTime: 60_000,
      }
    ),
    enabled: enabled && hasSessionsV2 && !!release,
  });
}

/**
 * The row of `release` in `projectId`, if it had sessions.
 */
export function findReleaseHealth(
  rows: ReleaseHealthRow[] | undefined,
  release: string,
  projectId: number
) {
  return rows?.find(row => row.release === release && row.projectId === projectId);
}

/**
 * A rate's change against the previous release, in percentage points, or null
 * when either side has none.
 */
export function rateDelta(current: number | null, previous: number | null | undefined) {
  if (current === null || previous === null || previous === undefined) {
    return null;
  }
  return (current - previous) * 100;
}
