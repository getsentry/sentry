import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import type {PageFilters} from 'sentry/types/core';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';

export function getSessionsPathname(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/explore/sessions/`);
}

/**
 * The session health issues in the issue stream: the nightly regressions and
 * what session health monitors, SLOs and flag guardrails opened, in the page's
 * projects, environments and date range.
 */
export function getSessionRegressionsIssuesTarget(
  organizationSlug: string,
  selection?: PageFilters
) {
  return {
    pathname: normalizeUrl(`/organizations/${organizationSlug}/issues/`),
    query: {
      query: SESSION_REGRESSIONS_QUERY,
      ...(selection
        ? {
            project: selection.projects.map(String),
            environment: selection.environments,
            ...normalizeDateTimeParams(selection.datetime),
          }
        : {statsPeriod: '24h'}),
    },
  };
}

export const SESSION_REGRESSIONS_QUERY =
  'is:unresolved issue.type:[session_health_regression,session_health]';

export function getSessionTelemetryPathname(organizationSlug: string, sessionId: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/explore/users/sessions/${encodeURIComponent(sessionId)}/`
  );
}

export function getUserPathname(organizationSlug: string, userId: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/explore/users/${encodeURIComponent(userId)}/`
  );
}

export function getIssuePathname(organizationSlug: string, groupId: number) {
  return normalizeUrl(`/organizations/${organizationSlug}/issues/${groupId}/`);
}
