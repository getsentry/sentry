import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {
  HealthMarker,
  HealthMarkerPayload,
  LiveSessions,
  SessionRegression,
  SessionRow,
} from './types';

export const SESSIONS_REFERRER = 'api.explore.sessions';

export const SESSIONS_COUNT = 'count_unique(session.id)';
export const USERS_COUNT = 'count_unique(user.id)';

function dateTimeQuery(selection: PageFilters) {
  return {
    project: selection.projects,
    environment: selection.environments,
    ...normalizeDateTimeParams(selection.datetime),
  };
}

// Sessions list.

export const SESSION_SORTS = [
  'started',
  '-started',
  'lastSeen',
  '-lastSeen',
  'duration',
  '-duration',
  'errors',
  '-errors',
] as const;
export type SessionSort = (typeof SESSION_SORTS)[number];

export function useSessionsList({
  query,
  sort,
  cursor,
  perPage = 25,
  enabled = true,
}: {
  cursor: string | undefined;
  query: string;
  sort: SessionSort;
  enabled?: boolean;
  perPage?: number;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionRow[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...dateTimeQuery(selection),
          query: query || undefined,
          sort,
          cursor,
          per_page: perPage,
        },
        staleTime: 30_000,
      }
    ),
    select: selectJsonWithHeaders,
    enabled: isReady && enabled,
  });
}

// Live sessions.

export const LIVE_WINDOWS = [1, 5, 15, 30] as const;
export type LiveWindow = (typeof LIVE_WINDOWS)[number];
export const LIVE_REFRESH_MS = 5_000;

/**
 * The sessions active now, refreshed every few seconds unless paused.
 * Reads the selected projects and environments; the date range does not apply.
 */
export function useLiveSessions({
  query,
  liveWindow,
  enabled = true,
  paused = false,
}: {
  liveWindow: LiveWindow;
  query: string;
  enabled?: boolean;
  paused?: boolean;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<LiveSessions>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/live/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          project: selection.projects,
          environment: selection.environments,
          query: query || undefined,
          window: liveWindow,
        },
        staleTime: 0,
      }
    ),
    enabled: isReady && enabled,
    refetchInterval: paused ? false : LIVE_REFRESH_MS,
    placeholderData: previous => previous,
  });
}

// Session health regressions: the session regression detector's issues.

/**
 * The detector's issues in the selected projects that were open in the date
 * range, newest first. `status: 'all'` adds the resolved ones.
 */
export function useSessionRegressions({
  status = 'open',
  refetchInterval,
}: {refetchInterval?: number | false; status?: 'open' | 'all'} = {}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionRegression[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/regressions/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {...dateTimeQuery(selection), status},
        staleTime: 60_000,
      }
    ),
    enabled: isReady,
    refetchInterval,
    placeholderData: previous => previous,
  });
}

/**
 * The LLM cost of each session: the sum of `gen_ai.cost.total_tokens` over the
 * spans carrying its `session.id`. Sessions with no AI spans are left out.
 */
export function useSessionCosts(sessionIds: string[]) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const {data, isPending, error} = useQuery({
    ...apiOptions.as<{data: Array<Record<string, string | number | null>>}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...dateTimeQuery(selection),
          dataset: DiscoverDatasets.SPANS,
          field: ['session.id', 'sum(gen_ai.cost.total_tokens)'],
          query: `session.id:[${sessionIds.join(',')}] has:gen_ai.cost.total_tokens`,
          per_page: sessionIds.length,
          referrer: `${SESSIONS_REFERRER}.costs`,
        },
        staleTime: 60_000,
      }
    ),
    enabled: isReady && sessionIds.length > 0,
  });

  const costs = new Map<string, number>();
  for (const row of data?.data ?? []) {
    const id = row['session.id'];
    const cost = row['sum(gen_ai.cost.total_tokens)'];
    if (typeof id === 'string' && typeof cost === 'number') {
      costs.set(id.replaceAll('-', '').toLowerCase(), cost);
    }
  }
  return {costs, isPending, error};
}

export function getSessionCost(costs: Map<string, number>, sessionId: string) {
  return costs.get(sessionId.replaceAll('-', '').toLowerCase()) ?? null;
}

// Aggregates over the sessions dataset.

export function useSessionsAggregates({
  fields,
  query,
  sort,
  enabled = true,
  perPage = 20,
}: {
  fields: string[];
  query: string;
  enabled?: boolean;
  perPage?: number;
  sort?: string;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<{
      data: Array<Record<string, string | number | null>>;
      meta?: {fields?: Record<string, string>};
    }>()('/organizations/$organizationIdOrSlug/events/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        ...dateTimeQuery(selection),
        dataset: DiscoverDatasets.SESSIONS,
        field: fields,
        query: query || undefined,
        sort,
        per_page: perPage,
        referrer: `${SESSIONS_REFERRER}.aggregates`,
      },
      staleTime: 30_000,
    }),
    enabled: isReady && enabled && fields.length > 0,
  });
}

// Health markers.

/**
 * The platform's default markers, as `sentry.sessions_v2.health_markers` lists them.
 */
export const DEFAULT_HEALTH_MARKERS: HealthMarker[] = [
  {
    id: 'crashed',
    name: t('Crashed'),
    query: 'session.status:crashed',
    kind: 'session',
    projectId: null,
    isDefault: true,
    createdBy: null,
    dateCreated: null,
  },
  {
    id: 'anr',
    name: t('ANR'),
    query: 'session.status:abnormal',
    kind: 'session',
    projectId: null,
    isDefault: true,
    createdBy: null,
    dateCreated: null,
  },
  {
    id: 'errored',
    name: t('Errored'),
    query: 'session.status:errored',
    kind: 'session',
    projectId: null,
    isDefault: true,
    createdBy: null,
    dateCreated: null,
  },
  {
    id: 'unhandled',
    name: t('Unhandled'),
    query: 'session.status:unhandled',
    kind: 'session',
    projectId: null,
    isDefault: true,
    createdBy: null,
    dateCreated: null,
  },
];

/**
 * The markers of the selected projects: organization-wide ones, the selected
 * projects' own, and their classifiers. Without `project`, every project's.
 */
function healthMarkersApiOptions(organizationSlug: string, projects: number[]) {
  return apiOptions.as<HealthMarker[]>()(
    '/organizations/$organizationIdOrSlug/sessions-v2/health-markers/',
    {
      path: {organizationIdOrSlug: organizationSlug},
      query: {project: projects},
      staleTime: 60_000,
    }
  );
}

/**
 * Every cached marker list, whichever projects it was read for.
 */
function healthMarkersQueryFilter(organizationSlug: string) {
  return apiOptions.queryFilter(
    '/organizations/$organizationIdOrSlug/sessions-v2/health-markers/',
    {path: {organizationIdOrSlug: organizationSlug}}
  );
}

/**
 * The health markers of `projects`, by default the page's selected projects.
 */
export function useHealthMarkers({projects}: {projects?: number[]} = {}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const result = useQuery(
    healthMarkersApiOptions(organization.slug, projects ?? selection.projects)
  );
  return {markers: result.data ?? [], isPending: result.isPending, error: result.error};
}

type SaveMarkerVariables = {payload: HealthMarkerPayload; id?: string};

export function useSaveHealthMarker() {
  const organization = useOrganization();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({payload, id}: SaveMarkerVariables) =>
      fetchMutation<HealthMarker>({
        url: id
          ? getApiUrl(
              '/organizations/$organizationIdOrSlug/sessions-v2/health-markers/$markerId/',
              {path: {organizationIdOrSlug: organization.slug, markerId: id}}
            )
          : getApiUrl(
              '/organizations/$organizationIdOrSlug/sessions-v2/health-markers/',
              {path: {organizationIdOrSlug: organization.slug}}
            ),
        method: id ? 'PUT' : 'POST',
        data: payload,
      }),
    onSuccess: () =>
      queryClient.invalidateQueries(healthMarkersQueryFilter(organization.slug)),
  });
}

export function useDeleteHealthMarker() {
  const organization = useOrganization();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) =>
      fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/sessions-v2/health-markers/$markerId/',
          {path: {organizationIdOrSlug: organization.slug, markerId: id}}
        ),
        method: 'DELETE',
      }),
    onSuccess: () =>
      queryClient.invalidateQueries(healthMarkersQueryFilter(organization.slug)),
  });
}

/**
 * The share of sessions a marker matches, as the sessions dataset computes it.
 * Backticks would end the argument early, so a query holding one cannot be a
 * marker.
 */
export function markerRateField(query: string) {
  return `marker_rate(\`${query}\`)`;
}

export function markerCountField(query: string) {
  return `count_unique_if(\`${query}\`,session.id)`;
}

/**
 * The classifiers whose verdicts are on the selected projects' sessions: one
 * per enabled classifier, as the health markers API lists them
 * (`classifier:<attribute>`).
 */
export function useSessionClassifiers() {
  const {markers, isPending} = useHealthMarkers();
  const {selection} = usePageFilters();
  // The markers list is the organization's; keep the selected projects' classifiers.
  const projects = new Set(selection.projects.filter(project => project !== -1));
  const classifiers = markers
    .filter(
      marker =>
        marker.source === 'classifier' &&
        (projects.size === 0 ||
          marker.projectId === null ||
          projects.has(marker.projectId))
    )
    .map(marker => ({
      attribute: marker.id.replace(/^classifier:/, ''),
      name: marker.name,
      model: marker.model ?? null,
    }));
  return {classifiers, isPending};
}

/**
 * Of the sessions a classifier looked at, the share it matched.
 */
export function classifierRateField(attribute: string) {
  return `classifier_rate(${attribute})`;
}

export function isValidMarkerQuery(query: string) {
  return query.trim().length > 0 && !query.includes('`');
}
