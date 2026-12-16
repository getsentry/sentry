import {useMemo} from 'react';
import {useQueries} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';

/**
 * The SDK mirrors the `server_trace` span link of the pageload's `browser.request` span into
 * this attribute as `<traceId>-<spanId>-<sampled>`, because the trace endpoint does not return
 * span links and EAP cannot filter links by type yet (same as `sentry.previous_trace`).
 */
export const SERVER_TRACE_ATTRIBUTE = 'sentry.server_trace';

export interface ServerTraceLink {
  sampled: boolean;
  spanId: string;
  traceId: string;
}

export type LinkedTraceResult =
  | {data: TraceTree.EAPTrace; status: 'loaded'}
  | {status: 'pending' | 'error'};

export type LinkedTraces = Map<string, LinkedTraceResult>;

export function getServerTraceLink(span: {
  additional_attributes?: Record<string, number | string>;
  op?: string;
}): ServerTraceLink | null {
  const value = span.additional_attributes?.[SERVER_TRACE_ATTRIBUTE];
  if (typeof value !== 'string') {
    return null;
  }
  const [traceId, spanId, sampled] = value.split('-');
  if (!traceId || !spanId) {
    return null;
  }
  return {traceId, spanId, sampled: sampled !== '0'};
}

function collectServerTraceLinks(
  items: TraceTree.EAPTrace,
  links: Map<string, {link: ServerTraceLink; timestamp: number}>
) {
  for (const item of items) {
    if (!('is_transaction' in item)) {
      continue;
    }
    if (item.op === 'browser.request') {
      const link = getServerTraceLink(item);
      if (link?.sampled && !links.has(link.traceId)) {
        links.set(link.traceId, {link, timestamp: item.start_timestamp});
      }
    }
    collectServerTraceLinks(item.children, links);
  }
}

/**
 * Loads the server traces that the pageloads of this trace link to, so the tree can show them
 * under the `browser.request` span that made the request.
 */
export function useLinkedServerTraces(trace: TraceTree.EAPTrace | undefined): {
  isPending: boolean;
  linkedTraces: LinkedTraces | undefined;
} {
  const organization = useOrganization();

  const links = useMemo(() => {
    const result = new Map<string, {link: ServerTraceLink; timestamp: number}>();
    if (trace) {
      collectServerTraceLinks(trace, result);
    }
    return [...result.values()];
  }, [trace]);

  const queries = useQueries({
    queries: links.map(({link, timestamp}) => ({
      ...apiOptions.as<TraceTree.EAPTrace>()(
        '/organizations/$organizationIdOrSlug/trace/$traceId/',
        {
          path: {organizationIdOrSlug: organization.slug, traceId: link.traceId},
          query: {
            project: -1,
            timestamp,
            limit: 10_000,
            additional_attributes: [
              'transaction.span_id',
              'http.response.status_code',
              'span.status',
            ],
            referrer: 'api.trace-view.linked-server-trace',
          },
          staleTime: Infinity,
        }
      ),
      retry: false,
    })),
  });

  const queriesKey = queries.map(q => `${q.status}:${q.dataUpdatedAt}`).join('|');

  return useMemo(() => {
    if (!trace) {
      return {isPending: false, linkedTraces: undefined};
    }
    const linkedTraces: LinkedTraces = new Map();
    let isPending = false;
    links.forEach(({link}, i) => {
      const query = queries[i];
      if (!query || query.status === 'pending') {
        isPending = true;
        linkedTraces.set(link.traceId, {status: 'pending'});
      } else if (query.status === 'error') {
        linkedTraces.set(link.traceId, {status: 'error'});
      } else {
        linkedTraces.set(link.traceId, {status: 'loaded', data: query.data});
      }
    });
    return {isPending, linkedTraces};
    // `queries` is a new array on every render, so key on the query states.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trace, links, queriesKey]);
}
