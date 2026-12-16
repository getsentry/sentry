import {useMemo} from 'react';
import {skipToken, useQuery} from '@tanstack/react-query';

import {escapeDoubleQuotes} from 'sentry/utils';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {MINUTE} from 'sentry/utils/formatters';
import {escapeFilterValue} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {Anomaly} from './types';

const MAX_SPANS = 1000;
const EVENTS = '/organizations/$organizationIdOrSlug/events/';

type TraceRow = {trace: string};
type Span = TraceRow & {
  environment: string | null;
  parent_span: string | null;
  project: string;
  'project.id': number;
  'span.domain': string | null;
  span_id: string;
  timestamp: string;
};

export type ServiceNode = {
  callers: Set<string>;
  calls: Set<string>;
  environment: string;
  id: string;
  name: string;
  timestamp: string;
  trace: string;
  // Only domains observed on direct calls from the affected service can be
  // matched to its outbound detector series, never inferred from project names.
  inboundDomains?: Set<string>;
};

function sampleQuery({evidence, detectedAt, environment}: Anomaly) {
  const {signal, dimensionValue, metric, startedAt, changeType} = evidence;
  if (!detectedAt || !startedAt || changeType === 'drop' || changeType === 'silence') {
    return null;
  }
  const onset = Date.parse(startedAt);
  const detection = Date.parse(detectedAt);
  if (!(onset <= detection)) {
    return null;
  }
  const dimension =
    dimensionValue && `"${escapeDoubleQuotes(escapeFilterValue(dimensionValue))}"`;
  let dataset = 'spans';
  let query: string;
  switch (signal) {
    case 'outbound_http':
      if (!dimension) {
        return null;
      }
      query = `span.op:http.client span.domain:${dimension}`;
      break;
    case 'outbound_db':
      if (!dimension) {
        return null;
      }
      query = `span.category:db db.name:${dimension}`;
      break;
    case 'endpoints':
      if (!dimension) {
        return null;
      }
      query = `is_transaction:true transaction:${dimension}`;
      break;
    case 'failed_requests':
    case 'failed_rate':
      query = 'is_transaction:true http.response_status_code:>=500';
      break;
    case 'errors':
    case 'error_rate':
    case 'errors_by_release':
    case 'new_issue':
      dataset = 'errors';
      query = 'has:trace';
      if (signal === 'new_issue') {
        if (!dimensionValue || !/^[1-9]\d*$/.test(dimensionValue)) {
          return null;
        }
        query += ` issue.id:${dimensionValue}`;
      } else if (signal === 'errors_by_release') {
        if (!dimension) {
          return null;
        }
        query += ` release:${dimension}`;
      }
      break;
    default:
      return null;
  }
  if (metric === 'failure_rate') {
    query += ' !span.status:[ok,cancelled,unknown]';
  }
  if (!environment) {
    query += ' AND (!has:environment OR environment:"")';
  }
  // Sample the firing series, not unrelated high-volume traffic in the replay window.
  const start = signal === 'new_issue' ? detection - 15 * MINUTE : onset;
  const end = Math.min(detection, start + 15 * MINUTE) + MINUTE;
  return {dataset, query, start, end};
}

function traceFilter(rows: TraceRow[] | undefined) {
  const ids = new Set<string>();
  for (const {trace} of rows ?? []) {
    if (/^[a-f0-9]{32}$/i.test(trace)) {
      ids.add(trace);
    }
  }
  return ids.size ? `trace:[${Array.from(ids).join(',')}]` : undefined;
}

export function useServiceMesh(anomaly: Anomaly) {
  const {slug} = useOrganization();
  const path = {organizationIdOrSlug: slug};
  const sample = sampleQuery(anomaly);
  const errors = sample?.dataset === 'errors';
  const candidates = useQuery({
    ...apiOptions.as<{data: TraceRow[]}>()(EVENTS, {
      path: sample ? path : skipToken,
      query: sample
        ? {
            dataset: sample.dataset,
            project: anomaly.projectId,
            environment: anomaly.environment || undefined,
            start: new Date(sample.start).toISOString(),
            end: new Date(sample.end).toISOString(),
            query: sample.query,
            field: ['trace', errors ? 'timestamp' : 'span.duration'],
            sort: errors ? '-timestamp' : '-span.duration',
            per_page: 80,
          }
        : undefined,
      staleTime: 5 * MINUTE,
    }),
    retry: false,
  });
  // -1 asks the events endpoint for all projects accessible to this viewer. Allow
  // for upstream calls before the matching span and downstream calls after it.
  const scope = sample && {
    dataset: 'spans',
    project: -1,
    start: new Date(sample.start - 5 * MINUTE).toISOString(),
    end: new Date(sample.end + 5 * MINUTE).toISOString(),
  };
  const filter = traceFilter(candidates.data?.data);
  const distributed = useQuery({
    ...apiOptions.as<{data: TraceRow[]}>()(EVENTS, {
      path: filter ? path : skipToken,
      query: {
        ...scope,
        query: `${filter} !project.id:${anomaly.projectId}`,
        field: ['trace', 'count()'],
        sort: '-count',
        per_page: 20,
      },
      staleTime: 5 * MINUTE,
    }),
    retry: false,
  });
  const traces = traceFilter(distributed.data?.data);
  const spans = useQuery({
    ...apiOptions.as<{data: Span[]}>()(EVENTS, {
      path: traces ? path : skipToken,
      query: {
        ...scope,
        query: traces,
        field: [
          'trace',
          'project',
          'project.id',
          'environment',
          'span_id',
          'parent_span',
          'span.domain',
          'timestamp',
        ],
        sort: 'trace',
        per_page: MAX_SPANS,
      },
      staleTime: 5 * MINUTE,
    }),
    retry: false,
  });
  const mesh = useMemo(
    () => spans.data && buildMesh(spans.data.data, anomaly),
    [spans.data, anomaly]
  );
  const failed = [candidates, distributed, spans].find(result => result.isError);
  return {
    mesh,
    failed,
    loading: candidates.isLoading || distributed.isLoading || spans.isLoading,
  };
}

export type ServiceMeshData = {
  columns: ServiceNode[][];
  nodes: Map<string, ServiceNode>;
  root: string;
  traceCount: number;
  truncated: boolean;
};

export function buildMesh(spans: Span[], anomaly: Anomaly): ServiceMeshData | null {
  const root = `${anomaly.projectId}:${anomaly.environment}`;
  const nodes = new Map<string, ServiceNode>();
  const traces = new Set<string>();
  // A span ID is only unique within its trace. A missing parent never implies
  // that the anomaly's project made the call.
  const byId = new Map(spans.map(span => [`${span.trace}:${span.span_id}`, span]));
  function service(span: Span) {
    const environment = span.environment ?? '';
    const id = `${span['project.id']}:${environment}`;
    let node = nodes.get(id);
    if (!node) {
      node = {
        id,
        name: span.project,
        environment,
        trace: span.trace,
        timestamp: span.timestamp,
        calls: new Set(),
        callers: new Set(),
      };
      nodes.set(id, node);
    }
    return node;
  }
  for (const span of spans) {
    if (!span.parent_span) {
      continue;
    }
    const parent = byId.get(`${span.trace}:${span.parent_span}`);
    if (
      !parent ||
      (parent['project.id'] === span['project.id'] &&
        parent.environment === span.environment)
    ) {
      continue;
    }
    const from = service(parent);
    const to = service(span);
    if (from === to) {
      continue;
    }
    from.calls.add(to.id);
    to.callers.add(from.id);
    if (from.id === root || to.id === root) {
      traces.add(span.trace);
    }
    const domain = parent['span.domain'];
    if (from.id === root && domain) {
      (to.inboundDomains ??= new Set()).add(domain);
    }
  }
  if (!nodes.has(root)) {
    return null;
  }
  // Walk both ways from the affected service. Assign a shared service only once,
  // retaining every edge (including cycles) and excluding disconnected fragments.
  const levels = new Map([[root, 0]]);
  const columns = new Map<number, ServiceNode[]>();
  for (const [id, level] of levels) {
    const node = nodes.get(id)!;
    const column = columns.get(level) ?? [];
    column.push(node);
    columns.set(level, column);
    for (const target of node.calls) {
      if (!levels.has(target)) {
        levels.set(target, level + 1);
      }
    }
    for (const source of node.callers) {
      if (!levels.has(source)) {
        levels.set(source, level - 1);
      }
    }
  }
  for (const id of nodes.keys()) {
    if (!levels.has(id)) {
      nodes.delete(id);
    }
  }
  // Keep peers together so reciprocal calls don't cut across the whole column.
  // Align direct callers with the destinations to their right where possible.
  const ordered = Array.from(columns)
    .sort(([a], [b]) => a - b)
    .map(([, column]) => column);
  const positions = new Map<string, number>();
  for (let i = ordered.length - 1; i >= 0; i--) {
    const column = ordered[i]!;
    const peers = new Map(column.map(node => [node.id, node]));
    const rank = (node: ServiceNode) => {
      for (const id of node.calls) {
        const position = positions.get(id);
        if (position !== undefined) {
          return position;
        }
      }
      return Infinity;
    };
    column.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
    const placed: ServiceNode[] = [];
    for (const node of column) {
      if (!peers.delete(node.id)) {
        continue;
      }
      placed.push(node);
      for (const id of node.calls) {
        const neighbor = peers.get(id);
        if (neighbor) {
          placed.push(neighbor);
          peers.delete(id);
        }
      }
    }
    ordered[i] = placed;
    placed.forEach((node, index) => positions.set(node.id, index));
  }
  return {
    root,
    nodes,
    columns: ordered,
    traceCount: traces.size,
    truncated: spans.length >= MAX_SPANS,
  };
}
