import {useCallback, useEffect, useRef, useState} from 'react';
import {useHover} from '@react-aria/interactions';
import {captureException} from '@sentry/react';
import {skipToken, useQuery, useQueryClient} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {RawCrumb} from 'sentry/types/breadcrumbs';
import type {EventTransaction} from 'sentry/types/event';
import type {Meta} from 'sentry/types/group';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {normalizeTimestampToSeconds} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {useProjects} from 'sentry/utils/useProjects';
import type {TraceItemDataset} from 'sentry/views/explore/types';
import {
  getRetryDelay,
  shouldRetryHandler,
} from 'sentry/views/insights/common/utils/retryHandlers';

interface UseTraceItemDetailsProps {
  /**
   * Every trace item belongs to a project.
   */
  projectId: string;
  /**
   * Sets referrer parameter in the API Payload. Set of allowed referrers are defined
   * as ALLOWED_EVENTS_REFERRERS on the backend.
   */
  referrer: string;
  /**
   * Every trace item belongs to a trace.
   */
  traceId: string;
  /**
   * The trace item ID representing an EAP trace item.
   */
  traceItemId: string;
  /**
   * The trace item type supported by the endpoint, currently only supports LOGS.
   */
  traceItemType: TraceItemDataset;
  /**
   * Alias for `enabled` in react-query.
   */
  enabled?: boolean;
  /** Opaque hint from the events response that returned this item. */
  routingHint?: string;
  /**
   * Optional Unix timestamp in seconds to disambiguate trace item lookup.
   */
  timestamp?: number | null;
}

export type TraceItemAttributeMeta = Pick<Meta, 'len' | 'rem'>;
interface TraceItemDetailsMetaRecord {
  meta: {value: {'': TraceItemAttributeMeta}};
}

export type TraceItemDetailsMeta = Record<string, TraceItemDetailsMetaRecord>;

export interface TraceItemDetailsResponse {
  attributes: TraceItemResponseAttribute[];
  itemId: string;
  meta: TraceItemDetailsMeta;
  timestamp: string;
  event?: {
    breadcrumbs?: {values: RawCrumb[]};
    contexts?: EventTransaction['contexts'];
    extra?: EventTransaction['context'];
  };
  links?: TraceItemResponseLink[];
}

// Span links are stored as JSON-encoded attributes in EAP for now. The backend
// decodes the JSON for us. Since links are so structurally similar to spans, the types are similar as well.
export type TraceItemResponseLink = {
  itemId: string;
  traceId: string;
  attributes?: TraceItemResponseAttribute[];
  /** Absent when the SDK did not record the sampling decision. */
  sampled?: boolean;
};

type TraceItemDetailsUrlParams = {
  organizationSlug: string;
  projectSlug: string;
  traceItemId: string;
};

type TraceItemDetailsQueryParams = {
  referrer: string;
  traceId: string;
  traceItemType: TraceItemDataset;
  end?: string;
  routingHint?: string;
  start?: string;
  statsPeriod?: string | null;
  timestamp?: number;
  utc?: string;
};

type TraceItemDetailsApiQuery = {
  item_type: TraceItemDataset;
  referrer: string;
  trace_id: string;
  end?: string;
  start?: string;
  statsPeriod?: string | null;
  timestamp?: number;
  utc?: string;
};

export type TraceItemResponseAttribute = (
  | {name: string; type: 'str'; value: string}
  | {name: string; type: 'int'; value: number}
  | {name: string; type: 'float'; value: number}
  | {name: string; type: 'bool'; value: boolean}
  | {name: string; type: 'array'; value: Array<string | number | boolean>}
) & {rawName?: string};

/**
 * The scalar value an attribute flattens to for the string-keyed maps field
 * renderers consume. Array attributes are JSON-encoded into this shape.
 */
export type TraceItemAttributeScalarValue = Exclude<
  TraceItemResponseAttribute,
  {type: 'array'}
>['value'];

/**
 * Flattens an attribute to a scalar for the string-keyed maps field renderers
 * consume. Arrays are JSON-encoded so the representation matches the attribute
 * tree rather than a lossy comma-join.
 */
export function getScalarAttributeValue(
  attribute: TraceItemResponseAttribute
): TraceItemAttributeScalarValue {
  return attribute.type === 'array' ? JSON.stringify(attribute.value) : attribute.value;
}

/**
 * Query hook fetching trace item details in EAP.
 */
export function useTraceItemDetails(props: UseTraceItemDetailsProps) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const {fetching} = useProjects();
  const project = useProjectFromId({project_id: props.projectId});
  const enabled = (props.enabled ?? true) && !!project;

  // Only capture exception if the project is not found and the query is enabled.
  if ((props.enabled ?? true) && !project && !fetching) {
    captureException(
      new Error(`Project "${props.projectId}" not found in useTraceItemDetails`)
    );
  }

  const timeQueryParams = defined(props.timestamp)
    ? {timestamp: normalizeTimestampToSeconds(props.timestamp)}
    : normalizeDateTimeParams(selection.datetime);

  const result = useQuery({
    ...traceItemDetailsApiOptions({
      organizationSlug: organization.slug,
      projectSlug: project?.slug ?? '',
      traceItemId: props.traceItemId,
      traceItemType: props.traceItemType,
      referrer: props.referrer,
      traceId: props.traceId,
      routingHint: props.routingHint,
      ...timeQueryParams,
    }),
    enabled,
    retry: shouldRetryHandler,
    retryDelay: getRetryDelay,
  });

  return result;
}

export function traceItemDetailsApiOptions({
  organizationSlug,
  projectSlug,
  traceItemId,
  traceItemType,
  referrer,
  traceId,
  routingHint,
  timestamp,
  statsPeriod,
  start,
  end,
  utc,
}: TraceItemDetailsUrlParams & TraceItemDetailsQueryParams) {
  const timeQuery: Partial<TraceItemDetailsApiQuery> =
    timestamp === undefined
      ? {
          ...(defined(statsPeriod) ? {statsPeriod} : {}),
          ...(defined(start) ? {start} : {}),
          ...(defined(end) ? {end} : {}),
          ...(defined(utc) ? {utc} : {}),
        }
      : {timestamp};

  return apiOptions.as<TraceItemDetailsResponse>()(
    '/projects/$organizationIdOrSlug/$projectIdOrSlug/trace-items/$itemId/',
    {
      path:
        organizationSlug && projectSlug && traceItemId
          ? {
              organizationIdOrSlug: organizationSlug,
              projectIdOrSlug: projectSlug,
              itemId: traceItemId,
            }
          : skipToken,
      query: {
        item_type: traceItemType,
        referrer,
        trace_id: traceId,
        routing_hint: routingHint || undefined,
        ...timeQuery,
      },
      staleTime: Infinity,
    }
  );
}

/**
 * URL of the raw trace item details response, for links the browser opens directly.
 * Returns undefined when the item can't be identified.
 */
export function getTraceItemDetailsJsonUrl({
  organizationSlug,
  projectSlug,
  traceItemId,
  traceItemType,
  traceId,
  timestamp,
  routingHint,
  debug,
}: TraceItemDetailsUrlParams &
  Pick<
    TraceItemDetailsQueryParams,
    'routingHint' | 'timestamp' | 'traceId' | 'traceItemType'
  > & {
    /** Adds debug info to the response. Only has an effect for superusers. */
    debug?: boolean;
  }): string | undefined {
  if (!projectSlug || !traceItemId || !traceId) {
    return undefined;
  }

  const query = new URLSearchParams({item_type: traceItemType, trace_id: traceId});
  if (debug) {
    query.set('debug', 'true');
  }
  if (defined(timestamp)) {
    query.set('timestamp', String(normalizeTimestampToSeconds(timestamp)));
  }
  if (routingHint) {
    query.set('routing_hint', routingHint);
  }

  return resolveHostname(
    `/api/0${getApiUrl(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/trace-items/$itemId/',
      {
        path: {
          organizationIdOrSlug: organizationSlug,
          projectIdOrSlug: projectSlug,
          itemId: traceItemId,
        },
      }
    )}?${query}`
  );
}

function useTraceItemDetailsPrefetch({
  traceItemId,
  projectId,
  traceId,
  traceItemType,
  referrer,
  timestamp,
  routingHint,
}: UseTraceItemDetailsProps) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const project = useProjectFromId({project_id: projectId});
  const queryClient = useQueryClient();
  const [shouldFetch, setShouldFetch] = useState(false);

  const detailsApiOptions = traceItemDetailsApiOptions({
    organizationSlug: organization.slug,
    projectSlug: project?.slug ?? '',
    traceItemId,
    traceItemType,
    referrer,
    traceId,
    routingHint,
    ...(timestamp
      ? {timestamp: normalizeTimestampToSeconds(timestamp)}
      : normalizeDateTimeParams(selection.datetime)),
  });

  const {data, isFetching} = useQuery({
    ...detailsApiOptions,
    enabled: shouldFetch && !!project?.slug,
  });

  const prefetch = useCallback(() => setShouldFetch(true), []);

  const fetchDetails = async () => {
    if (!project?.slug) {
      return;
    }
    const response = await queryClient.fetchQuery(detailsApiOptions);
    return response.json;
  };

  return {
    fetchDetails,
    prefetch,
    project,
    traceItemMeta: data?.meta,
    traceItemAttributes: data?.attributes,
    isPending: isFetching,
  };
}

export function usePrefetchTraceItemDetailsOnHover({
  traceItemId,
  projectId,
  traceId,
  traceItemType,
  referrer,
  timestamp,
  routingHint,
  sharedHoverTimeoutRef,
  timeout,
}: UseTraceItemDetailsProps & {
  /**
   * A ref to a shared timeout so multiple hover events can be handled
   * without creating multiple timeouts and firing multiple prefetches.
   */
  sharedHoverTimeoutRef: React.MutableRefObject<NodeJS.Timeout | null>;
  /**
   * Custom timeout for the prefetched item.
   */
  timeout: number;
}) {
  const {fetchDetails, prefetch, project, traceItemMeta, traceItemAttributes, isPending} =
    useTraceItemDetailsPrefetch({
      traceItemId,
      projectId,
      traceId,
      traceItemType,
      referrer,
      timestamp,
      routingHint,
    });

  const ownHoverTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  const clearSharedHoverTimeout = useCallback(() => {
    if (sharedHoverTimeoutRef.current) {
      clearTimeout(sharedHoverTimeoutRef.current);
      sharedHoverTimeoutRef.current = null;
    }
    ownHoverTimeoutRef.current = null;
  }, [sharedHoverTimeoutRef]);

  const {hoverProps} = useHover({
    onHoverStart: () => {
      clearSharedHoverTimeout();
      const timeoutId = setTimeout(prefetch, timeout);
      sharedHoverTimeoutRef.current = timeoutId;
      ownHoverTimeoutRef.current = timeoutId;
    },
    onHoverEnd: clearSharedHoverTimeout,
  });

  useEffect(
    () => () => {
      if (ownHoverTimeoutRef.current === null) {
        return;
      }
      clearTimeout(ownHoverTimeoutRef.current);
      if (sharedHoverTimeoutRef.current === ownHoverTimeoutRef.current) {
        sharedHoverTimeoutRef.current = null;
      }
    },
    [sharedHoverTimeoutRef]
  );

  return {
    fetchTraceItemDetails: fetchDetails,
    hoverProps,
    prefetch,
    isProjectReady: Boolean(project?.slug),
    traceItemMeta,
    traceItemAttributes,
    isTraceItemDetailsPending: isPending,
  };
}

export function usePrefetchTraceItemDetailsOnMount({
  prefetch,
  enabled,
  isProjectReady,
}: {
  isProjectReady: boolean;
  prefetch: () => void;
  enabled?: boolean;
}) {
  const hasPrefetched = useRef(false);
  // oxlint-disable-next-line react/refs
  if (enabled && isProjectReady && !hasPrefetched.current) {
    hasPrefetched.current = true;
    prefetch();
  }
}
