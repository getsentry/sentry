import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import type {NewQuery, Organization} from 'sentry/types/organization';
import {EventView} from 'sentry/utils/discover/eventView';
import {getAggregateAlias} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {defaultLogFields} from 'sentry/views/explore/contexts/logs/fields';
import {OurLogKnownFieldKey} from 'sentry/views/explore/logs/types';
import {getLogsUrl} from 'sentry/views/explore/logs/utils';

import {
  hasQueryTransformations,
  toAggregateFields,
  toEventsApiSort,
  toMode,
  toPageFilters,
} from './queryEmbedParams';

export type LogsQueryData = EmbedOutput<'logsQuery'>;

/**
 * What the Logs page charts when a query names no aggregate of its own.
 * Kept in step with `DEFAULT_LOGS_TIMESERIES_Y_AXIS`.
 */
const DEFAULT_AGGREGATE = 'count(message)';

export function getLogsGroupBy(data: LogsQueryData): string[] {
  return data.mode === 'aggregate' ? (data.groupBy ?? []).filter(Boolean) : [];
}

/**
 * An aggregate logs query that groups by nothing collapses to a single
 * `count(message)` row, which reads better as a chart than a one-row table.
 */
export function hasNoGroupBy(data: LogsQueryData): boolean {
  return data.mode === 'aggregate' && getLogsGroupBy(data).length === 0;
}

export function resolveLogsYAxes(data: LogsQueryData): string[] {
  return data.yAxes?.length ? data.yAxes : [DEFAULT_AGGREGATE];
}

export function getLogsQueryFields(data: LogsQueryData): string[] {
  if (data.mode === 'samples') {
    return data.fields?.length ? data.fields : defaultLogFields();
  }

  // The aggregates table lists the grouping columns followed by the
  // aggregates, the same shape `getLogsAggregatesFields` builds.
  return Array.from(new Set([...getLogsGroupBy(data), ...resolveLogsYAxes(data)]));
}

/**
 * The logs dataset rejects an `orderby` naming a column the query never
 * selected — "orderby must also be in the selected columns or groupby" — which
 * fails the whole table request rather than degrading. Seer can ask for a
 * `sort` it left out of `fields`, so fall back to a column the query actually
 * selects. Samples always select `timestamp` (see `LOG_SAMPLE_ROW_FIELDS`), so
 * they fall back to newest first, and aggregates to their trailing y-axis.
 *
 * An aggregate sort has to reach `EventView` in its alias spelling, the only
 * one it keeps. Spelled `-count(message)`, it was dropped, leaving the table
 * unsorted and the chart ranking its groups differently from the table's rows.
 */
function resolveLogsSort(data: LogsQueryData, fields: string[]): string {
  const fallback =
    data.mode === 'samples' && fields.includes(OurLogKnownFieldKey.TIMESTAMP)
      ? `-${OurLogKnownFieldKey.TIMESTAMP}`
      : `-${getAggregateAlias(fields.at(-1) ?? DEFAULT_AGGREGATE)}`;

  return toEventsApiSort(data.sort, fields, fallback);
}

/**
 * Samples lead each row with the logs table's severity dot and precise
 * timestamp, so fetch what those need even when Seer's columns leave them out.
 * They are requested, not shown: the table's columns stay `getLogsQueryFields`.
 */
const LOG_SAMPLE_ROW_FIELDS = [
  OurLogKnownFieldKey.SEVERITY,
  OurLogKnownFieldKey.SEVERITY_NUMBER,
  OurLogKnownFieldKey.TIMESTAMP,
  OurLogKnownFieldKey.TIMESTAMP_PRECISE,
];

export function buildLogsEventView(data: LogsQueryData): EventView {
  const visibleFields = getLogsQueryFields(data);
  const fields =
    data.mode === 'samples'
      ? Array.from(new Set([...visibleFields, ...LOG_SAMPLE_ROW_FIELDS]))
      : visibleFields;
  const query: NewQuery = {
    id: undefined,
    name: data.title ?? 'Logs',
    fields,
    orderby: [resolveLogsSort(data, fields)],
    query: data.query,
    version: 2,
    dataset: DiscoverDatasets.OURLOGS,
  };

  return EventView.fromNewQueryWithPageFilters(query, toPageFilters(data));
}

export function getLogsQueryHref(
  data: LogsQueryData,
  organization: Organization
): string {
  const {query, mode, sort, fields, groupBy, yAxes, transformations, interval} = data;

  return getLogsUrl({
    organization,
    selection: toPageFilters(data),
    query,
    interval,
    mode: toMode(mode),
    field: fields,
    sortBy: sort,
    aggregateFields: toAggregateFields({
      groupBy,
      yAxes:
        !yAxes?.length && hasQueryTransformations(transformations)
          ? resolveLogsYAxes(data)
          : yAxes,
      transformations,
    }),
  });
}
