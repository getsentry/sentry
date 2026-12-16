import type {Path} from 'react-router';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {IssueCategory} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import type {QueryValue} from 'sentry/utils/queryString';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';

export const DEFAULT_QUERY = 'is:unresolved issue.priority:[high, medium]';

export enum Query {
  PRIORITIZED = DEFAULT_QUERY, // eslint-disable-line @typescript-eslint/prefer-literal-enum-member
  UNRESOLVED = 'is:unresolved',
  IGNORED = 'is:ignored',
  NEW = 'is:new',
  ARCHIVED = 'is:archived',
  ESCALATING = 'is:escalating',
  REGRESSED = 'is:regressed',
  REPROCESSING = 'is:reprocessing',
}

export enum IssueSortOptions {
  DATE = 'date',
  NEW = 'new',
  TRENDS = 'trends',
  FREQ = 'freq',
  USER = 'user',
  RECOMMENDED = 'recommended',
  // Escape hatches for comparing the two recommended scorers regardless of
  // which one the org's flag serves behind RECOMMENDED. Only reachable via the
  // sort query param.
  RECOMMENDED_V1 = 'recommended_v1',
  RECOMMENDED_EXPERIMENTAL = 'recommended_v2',
  PROGRESS = 'progress',
}

export const DEFAULT_ISSUE_STREAM_SORT = IssueSortOptions.DATE;

export function getSortLabel(key: string) {
  switch (key) {
    case IssueSortOptions.NEW:
      return t('Age');
    case IssueSortOptions.TRENDS:
      return t('Trends');
    case IssueSortOptions.FREQ:
      return t('Events');
    case IssueSortOptions.USER:
      return t('Users');
    case IssueSortOptions.RECOMMENDED:
    case IssueSortOptions.RECOMMENDED_V1:
    case IssueSortOptions.RECOMMENDED_EXPERIMENTAL:
      return t('Recommended');
    case IssueSortOptions.PROGRESS:
      return t('Progress');
    case IssueSortOptions.DATE:
    default:
      return t('Last Seen');
  }
}

export const DISCOVER_EXCLUSION_FIELDS: string[] = [
  'query',
  'status',
  'bookmarked_by',
  'assigned',
  'assigned_to',
  'unassigned',
  'subscribed_by',
  'active_at',
  'first_release',
  'first_seen',
  'is',
  '__text',
  'issue.priority',
  'issue.category',
  'issue.progress',
  'issue.type',
  'issue.seer_actionability',
  'issue.seer_last_run',
  'monitor',
];

const ISSUE_STREAM_SORT_LOCALSTORAGE_KEY = 'issue-stream-sort';

function makeSortStorageKey(orgSlug: string): string {
  return `${ISSUE_STREAM_SORT_LOCALSTORAGE_KEY}:${orgSlug}`;
}

export function getStoredIssueSort(orgSlug: string): IssueSortOptions | null {
  const value = localStorageWrapper.getItem(makeSortStorageKey(orgSlug));
  if (value && Object.values(IssueSortOptions).includes(value as IssueSortOptions)) {
    return value as IssueSortOptions;
  }
  return null;
}

export function setStoredIssueSort(orgSlug: string, sort: IssueSortOptions): void {
  localStorageWrapper.setItem(makeSortStorageKey(orgSlug), sort);
}

export function createIssueLink({
  organization,
  data,
  eventId,
  referrer,
  pageQuery,
  query,
}: {
  data: Event | Group;
  organization: Organization;
  pageQuery: Partial<
    Record<
      'environment' | 'project' | 'sort' | 'statsPeriod' | 'start' | 'end' | 'utc',
      QueryValue
    >
  >;
  eventId?: string;
  query?: string;
  referrer?: string;
}): Pick<Path, 'pathname' | 'search'> {
  const {id, project} = data as Group;
  const {eventID: latestEventId, groupID} = data as Event;

  // If we have passed in a custom event ID, use it; otherwise use default
  const finalEventId = eventId ?? latestEventId;
  // Limited to errors: other categories, such as metric issues, pick a window of
  // their own that a feed range would override.
  const carryTimeRange =
    organization.features.includes('issue-details-feed-time-range') &&
    'issueCategory' in data &&
    data.issueCategory === IssueCategory.ERROR;
  const {statsPeriod, start, end, utc} = carryTimeRange
    ? normalizeDateTimeParams(pageQuery, {allowEmptyPeriod: true})
    : {};

  return {
    pathname: normalizeUrl(
      `/organizations/${organization.slug}/issues/${latestEventId ? groupID : id}/${
        finalEventId ? `events/${finalEventId}/` : ''
      }`
    ),
    search: `?${qs.stringify({
      referrer: referrer || 'event-or-group-header',
      query,
      // Add environment to the query if it was selected
      ...(pageQuery.environment === undefined
        ? {}
        : {environment: pageQuery.environment}),
      // This adds sort to the query if one was selected from the
      // issues list page
      ...(pageQuery.sort === undefined ? {} : {sort: pageQuery.sort}),
      // Page filters only write the time range to the URL when the user picked or
      // pinned one, so issue details keeps its "since first seen" default otherwise.
      statsPeriod,
      start,
      end,
      utc,
      // This appends _allp to the URL parameters if they have no
      // project selected ("all" projects included in results). This is
      // so that when we enter the issue details page and lock them to
      // a project, we can properly take them back to the issue list
      // page with no project selected (and not the locked project
      // selected)
      ...(pageQuery.project === undefined ? {_allp: 1} : {}),
      ...(project ? {project: project.id} : {}),
    })}`,
  };
}
