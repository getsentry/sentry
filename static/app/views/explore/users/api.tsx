import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {PageFilters} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {ConversationClassifier} from 'sentry/views/explore/conversations/hooks/useConversations';
import {markerCountField, useHealthMarkers} from 'sentry/views/explore/sessions/api';
import type {HealthMarker, SessionRow} from 'sentry/views/explore/sessions/types';

import type {SessionTelemetry} from './types';

export const USERS_REFERRER = 'api.explore.users';

/**
 * The most session ids put into one `session.id:[…]` filter.
 */
export const MAX_SESSION_IDS = 100;

type TableRow = Record<string, string | number | null>;
interface TableResponse {
  data: TableRow[];
  meta?: {fields?: Record<string, string>};
}

function dateTimeQuery(selection: PageFilters) {
  return {
    project: selection.projects,
    environment: selection.environments,
    ...normalizeDateTimeParams(selection.datetime),
  };
}

/**
 * Session ids come back with dashes from the sessions endpoints and without
 * them from the events endpoint; compare them in one form.
 */
export function normalizeSessionId(sessionId: string) {
  return sessionId.replaceAll('-', '').toLowerCase();
}

function filterQuery(base: string, key: string, value: string) {
  const search = new MutableSearch(base);
  search.addFilterValue(key, value);
  return search.formatString();
}

export function sessionIdsFilter(sessionIds: string[]) {
  return new MutableSearch('')
    .addFilterValueList('session.id', sessionIds.slice(0, MAX_SESSION_IDS))
    .formatString();
}

// Users list.

export const UNHEALTHY_QUERY =
  'session.status:[errored,crashed,abnormal,unhandled] OR session.errors:>0';

export const USER_FIELDS = {
  userId: 'user.id',
  email: 'any(user.email)',
  sessions: 'count_unique(session.id)',
  unhealthy: `count_unique_if(\`${UNHEALTHY_QUERY}\`,session.id)`,
  crashed: 'count_unique_if(`session.status:crashed`,session.id)',
  lastSeen: 'max(session.timestamp)',
} as const;

export interface UserSummary {
  crashed: number;
  email: string | null;
  lastSeen: number | null;
  sessions: number;
  unhealthy: number;
  userId: string;
}

export const USER_SORTS = ['-lastSeen', '-sessions', '-unhealthy'] as const;
export type UserSort = (typeof USER_SORTS)[number];

function toNumber(value: string | number | null | undefined) {
  return typeof value === 'number' ? value : Number(value ?? 0) || 0;
}

export function toUserSummary(row: TableRow): UserSummary | null {
  const userId = row[USER_FIELDS.userId];
  if (typeof userId !== 'string' || !userId) {
    return null;
  }
  const email = row[USER_FIELDS.email];
  const lastSeen = row[USER_FIELDS.lastSeen];
  return {
    userId,
    email: typeof email === 'string' && email ? email : null,
    sessions: toNumber(row[USER_FIELDS.sessions]),
    unhealthy: toNumber(row[USER_FIELDS.unhealthy]),
    crashed: toNumber(row[USER_FIELDS.crashed]),
    lastSeen: typeof lastSeen === 'number' ? lastSeen : null,
  };
}

/**
 * Users with sessions in the page filters' range, from the sessions dataset
 * grouped by `user.id`. `sessionIds` narrows them to the sessions that visited
 * a route.
 */
export function useUsersList({
  search,
  sort,
  cursor,
  sessionIds,
  enabled = true,
}: {
  cursor: string | undefined;
  search: string;
  sort: UserSort;
  enabled?: boolean;
  sessionIds?: string[];
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const query = new MutableSearch('has:user.id');
  if (search) {
    query.addContainsFilterValue('user.id', search);
  }
  const conditions = [query.formatString()];
  if (sessionIds) {
    conditions.push(sessionIdsFilter(sessionIds));
  }
  const sortField = {
    '-lastSeen': `-${USER_FIELDS.lastSeen}`,
    '-sessions': `-${USER_FIELDS.sessions}`,
    '-unhealthy': `-${USER_FIELDS.unhealthy}`,
  }[sort];

  return useQuery({
    ...apiOptions.as<TableResponse>()('/organizations/$organizationIdOrSlug/events/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        dataset: DiscoverDatasets.SESSIONS,
        field: Object.values(USER_FIELDS),
        query: conditions.join(' '),
        sort: sortField,
        cursor,
        per_page: 50,
        referrer: `${USERS_REFERRER}.list`,
      },
      staleTime: 30_000,
    }),
    select: selectJsonWithHeaders,
    // An empty route match has no users; asking with no ids would list them all.
    enabled: isReady && enabled && (sessionIds === undefined || sessionIds.length > 0),
  });
}

// Routes.

/**
 * The routes (`transaction`) of spans that carry a session id, busiest first,
 * for the page filter.
 */
export function useSessionRoutes({userSessionIds}: {userSessionIds?: string[]} = {}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const conditions = ['has:session.id', 'has:transaction'];
  if (userSessionIds) {
    conditions.push(sessionIdsFilter(userSessionIds));
  }
  const result = useQuery({
    ...apiOptions.as<TableResponse>()('/organizations/$organizationIdOrSlug/events/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        dataset: DiscoverDatasets.SPANS,
        field: ['transaction', 'count_unique(session.id)'],
        query: conditions.join(' '),
        sort: '-count_unique(session.id)',
        per_page: 50,
        referrer: `${USERS_REFERRER}.routes`,
      },
      staleTime: 60_000,
    }),
    enabled: isReady && (userSessionIds === undefined || userSessionIds.length > 0),
  });
  const routes = (result.data?.data ?? []).flatMap(row => {
    const route = row.transaction;
    return typeof route === 'string' && route ? [route] : [];
  });
  return {routes, isPending: result.isPending, error: result.error};
}

/**
 * The sessions whose spans visited `route`, as normalized ids. `null` while no
 * route is picked.
 */
export function useRouteSessionIds(route: string | null) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const result = useQuery({
    ...apiOptions.as<TableResponse>()('/organizations/$organizationIdOrSlug/events/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        dataset: DiscoverDatasets.SPANS,
        field: ['session.id', 'count()'],
        query: filterQuery('has:session.id', 'transaction', route ?? ''),
        per_page: MAX_SESSION_IDS,
        referrer: `${USERS_REFERRER}.route-sessions`,
      },
      staleTime: 60_000,
    }),
    enabled: isReady && !!route,
  });
  if (!route) {
    return {sessionIds: null, isPending: false, error: null};
  }
  const sessionIds = (result.data?.data ?? []).flatMap(row => {
    const id = row['session.id'];
    return typeof id === 'string' && id ? [normalizeSessionId(id)] : [];
  });
  return {sessionIds, isPending: result.isPending, error: result.error};
}

// A user's sessions.

export function useUserSessions({
  userId,
  cursor,
  query,
}: {
  cursor: string | undefined;
  query: string;
  userId: string;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionRow[]>()(
      '/organizations/$organizationIdOrSlug/users/$userId/sessions/',
      {
        path: {organizationIdOrSlug: organization.slug, userId},
        query: {
          ...dateTimeQuery(selection),
          query: query || undefined,
          sort: '-started',
          cursor,
          per_page: 50,
        },
        staleTime: 30_000,
      }
    ),
    select: selectJsonWithHeaders,
    enabled: isReady,
  });
}

/**
 * One session's latest state, for the telemetry view's header.
 */
export function useSession(sessionId: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionRow[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...dateTimeQuery(selection),
          query: sessionIdsFilter([sessionId]),
          per_page: 1,
        },
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
    select: data => data.json[0] ?? null,
  });
}

/**
 * Which session-kind health markers each session matches, keyed by normalized
 * session id. Conversation markers are judged on conversations, so they come
 * through the classifier hits instead.
 */
export function useMarkerHits(sessionIds: string[]) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const {markers} = useHealthMarkers();
  const sessionMarkers = markers.filter(
    marker => marker.kind === 'session' && !marker.query.includes('`')
  );
  const fields = sessionMarkers.map(marker => markerCountField(marker.query));

  const result = useQuery({
    ...apiOptions.as<TableResponse>()('/organizations/$organizationIdOrSlug/events/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        dataset: DiscoverDatasets.SESSIONS,
        field: ['session.id', ...fields],
        query: sessionIdsFilter(sessionIds),
        per_page: MAX_SESSION_IDS,
        referrer: `${USERS_REFERRER}.markers`,
      },
      staleTime: 30_000,
    }),
    enabled: isReady && sessionIds.length > 0 && fields.length > 0,
  });

  const hits = new Map<string, HealthMarker[]>();
  for (const row of result.data?.data ?? []) {
    const id = row['session.id'];
    if (typeof id !== 'string') {
      continue;
    }
    hits.set(
      normalizeSessionId(id),
      sessionMarkers.filter((_, index) => toNumber(row[fields[index]!]) > 0)
    );
  }
  return {hits, isPending: result.isPending && result.fetchStatus !== 'idle'};
}

/**
 * Rage clicks of each replay, by replay id.
 */
export function useReplayRageClicks(replayIds: string[]) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const result = useQuery({
    ...apiOptions.as<{data: Array<{count_rage_clicks: number | null; id: string}>}>()(
      '/organizations/$organizationIdOrSlug/replays/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...dateTimeQuery(selection),
          field: ['id', 'count_rage_clicks'],
          query: new MutableSearch('')
            .addFilterValueList('id', replayIds.slice(0, MAX_SESSION_IDS))
            .formatString(),
          per_page: MAX_SESSION_IDS,
        },
        staleTime: 60_000,
      }
    ),
    enabled: isReady && replayIds.length > 0,
  });
  const rageClicks = new Map<string, number>();
  for (const replay of result.data?.data ?? []) {
    rageClicks.set(replay.id.replaceAll('-', ''), replay.count_rage_clicks ?? 0);
  }
  return rageClicks;
}

/**
 * The classifiers that matched each conversation, by conversation id. Empty
 * without the classifiers feature, which is what returns them.
 */
export function useConversationClassifiers(conversationIds: string[]) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const result = useQuery({
    ...apiOptions.as<
      Array<{conversationId: string; classifiers?: ConversationClassifier[]}>
    >()('/organizations/$organizationIdOrSlug/agents/conversations/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        query: new MutableSearch('')
          .addFilterValueList(
            'gen_ai.conversation.id',
            conversationIds.slice(0, MAX_SESSION_IDS)
          )
          .formatString(),
        per_page: MAX_SESSION_IDS,
      },
      staleTime: 60_000,
    }),
    enabled:
      isReady &&
      conversationIds.length > 0 &&
      organization.features.includes('classifiers-ui'),
  });
  const classifiers = new Map<string, ConversationClassifier[]>();
  for (const conversation of result.data ?? []) {
    classifiers.set(conversation.conversationId, conversation.classifiers ?? []);
  }
  return classifiers;
}

// Telemetry of one session.

export function useSessionTelemetry(sessionId: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionTelemetry>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/$sessionId/telemetry/',
      {
        path: {organizationIdOrSlug: organization.slug, sessionId},
        query: dateTimeQuery(selection),
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
    retry: false,
  });
}

// A conversation's sessions and users.

export interface ConversationSessionLink {
  sessionId: string;
  userId: string | null;
}

/**
 * The sessions whose spans carry this conversation's id, with the user of each,
 * for the conversation's Session and User chips. Nothing is asked without the
 * sessions-v2 feature.
 */
export function useConversationSessions(conversationId: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const enabled =
    isReady && !!conversationId && organization.features.includes('sessions-v2');
  const result = useQuery({
    ...apiOptions.as<TableResponse>()('/organizations/$organizationIdOrSlug/events/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        dataset: DiscoverDatasets.SPANS,
        field: ['session.id', 'user.id', 'min(timestamp)'],
        query: filterQuery('has:session.id', 'gen_ai.conversation.id', conversationId),
        sort: 'min(timestamp)',
        per_page: 10,
        referrer: `${USERS_REFERRER}.conversation-sessions`,
      },
      staleTime: 60_000,
    }),
    enabled,
  });

  const links: ConversationSessionLink[] = [];
  const seen = new Set<string>();
  for (const row of result.data?.data ?? []) {
    const id = row['session.id'];
    if (typeof id !== 'string' || !id || seen.has(normalizeSessionId(id))) {
      continue;
    }
    seen.add(normalizeSessionId(id));
    const userId = row['user.id'];
    links.push({
      sessionId: id,
      userId: typeof userId === 'string' && userId ? userId : null,
    });
  }
  return links;
}
