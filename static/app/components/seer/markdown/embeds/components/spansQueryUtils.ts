import type {Query} from 'history';

import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import type {Organization, NewQuery} from 'sentry/types/organization';
import {EventView} from 'sentry/utils/discover/eventView';
import {getAggregateAlias} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {getIntervalOptionsForPageFilter} from 'sentry/utils/useChartInterval';
import {getExploreUrl} from 'sentry/views/explore/utils';

import {
  hasQueryTransformations,
  toAggregateFields,
  toMode,
  toPageFilters,
} from './queryEmbedParams';

export type SpansQueryData = EmbedOutput<'spansQuery'>;

const DEFAULT_SAMPLE_FIELDS = [
  'span.description',
  'span.op',
  'span.duration',
  'transaction',
  'timestamp',
];

/**
 * Explore's own default visualization, so a query that names no aggregate
 * charts the same series it would on the page the embed links to.
 */
const DEFAULT_AGGREGATE = 'count(span.duration)';

/**
 * How many groups a grouped chart plots. Explore allows nine; the preview
 * matches the row limit of the table underneath it instead, so every series
 * in the legend has a row to read it against.
 */
const CHART_TOP_EVENTS = 5;

function getSpansQueryFields(data: SpansQueryData): string[] {
  if (data.mode === 'samples') {
    return data.fields?.length ? data.fields : DEFAULT_SAMPLE_FIELDS;
  }

  const yAxes = data.yAxes?.length ? data.yAxes : [DEFAULT_AGGREGATE];
  return Array.from(new Set([...(data.groupBy ?? []).filter(Boolean), ...yAxes]));
}

// Seer sends one `sort`, but its two consumers spell an aggregate
// differently: the events API wants the alias `p95_span_duration`, while
// Explore's `aggregateSort` param is validated by exact match against the
// page's own y-axis and group-by values and so only accepts
// `p95(span.duration)`. Neither side reports a mismatch, and neither tolerates
// a sort that names no selected field — Explore silently drops one and falls
// back to its default ordering, while the events API rejects the whole request
// with "Cannot sort by a field that is not selected". So normalize at each
// edge instead of trusting the spelling that arrived, and fall back to the
// default ordering rather than forwarding a sort the fields don't name.

/** Finds which of `fields` a sort names, in either spelling. */
function findSortedField(sort: string, fields: string[]): string | undefined {
  const field = sort.startsWith('-') ? sort.slice(1) : sort;
  return fields.find(item => item === field || getAggregateAlias(item) === field);
}

/** Alias spelling, for the events API. Unrecognised sorts fall back. */
function toEventsApiSort(
  sort: string | undefined,
  fields: string[],
  fallback: string
): string {
  if (!sort) {
    return fallback;
  }

  const field = findSortedField(sort, fields);
  return field
    ? `${sort.startsWith('-') ? '-' : ''}${getAggregateAlias(field)}`
    : fallback;
}

/** Field spelling, for Explore's URL. Unrecognised sorts are dropped. */
function toExploreAggregateSort(
  sort: string | undefined,
  aggregateFields: string[]
): string | undefined {
  if (!sort) {
    return undefined;
  }

  const field = findSortedField(sort, aggregateFields);
  return field ? `${sort.startsWith('-') ? '-' : ''}${field}` : undefined;
}

export function buildSpansEventView(data: SpansQueryData): EventView {
  const fields = getSpansQueryFields(data);
  const defaultSort =
    data.mode === 'aggregate'
      ? `-${getAggregateAlias(data.yAxes?.[0] ?? DEFAULT_AGGREGATE)}`
      : '-timestamp';
  const query: NewQuery = {
    id: undefined,
    name: data.title ?? 'Spans',
    fields,
    orderby: [toEventsApiSort(data.sort, fields, defaultSort)],
    query: data.query,
    version: 2,
    dataset: DiscoverDatasets.SPANS,
  };

  return EventView.fromNewQueryWithPageFilters(query, toPageFilters(data));
}

export function getSpansQueryHref(
  data: SpansQueryData,
  organization: Organization
): string {
  const {query, mode, sort, fields, groupBy, yAxes, transformations, interval} = data;
  const aggregateYAxes =
    !yAxes?.length && (mode === 'aggregate' || hasQueryTransformations(transformations))
      ? [DEFAULT_AGGREGATE]
      : yAxes;

  return getExploreUrl({
    organization,
    selection: toPageFilters(data),
    query,
    interval,
    mode: toMode(mode),
    field: fields,
    sort: mode === 'samples' ? sort : undefined,
    aggregateSort:
      mode === 'aggregate'
        ? toExploreAggregateSort(sort, [
            ...(groupBy ?? []).filter(Boolean),
            ...(aggregateYAxes ?? []),
          ])
        : undefined,
    aggregateField: toAggregateFields({groupBy, yAxes: aggregateYAxes, transformations}),
  });
}

/**
 * The columns the chart splits its series on. Only an aggregate query groups;
 * a samples query always charts a single total series for the period.
 */
function getChartGroupBy(data: SpansQueryData): string[] {
  return data.mode === 'aggregate' ? (data.groupBy ?? []).filter(Boolean) : [];
}

/**
 * An aggregate spans query has "no group by" when the schema's explicit
 * `groupBy` is empty or absent. That collapses the results to a single row
 * per y-axis today, which reads better as a chart than a one-row table.
 */
export function hasNoGroupBy(data: SpansQueryData): boolean {
  return data.mode === 'aggregate' && getChartGroupBy(data).length === 0;
}

/**
 * Resolves which aggregates drive the chart's y-axis: the schema's explicit
 * `yAxes` hint when provided, otherwise Explore's default visualization —
 * which is also what a samples query, having named no aggregate at all,
 * charts.
 */
export function resolveChartYAxes(data: SpansQueryData): string[] {
  return data.yAxes?.length ? data.yAxes : [DEFAULT_AGGREGATE];
}

/**
 * The interval Explore's own chart starts on for this range, so the preview
 * buckets the same way as the page "View Spans" opens. Left to itself,
 * events-stats picks one from the range alone (15m for anything up to an hour)
 * and rejects one longer than the range, so a short incident window would fail
 * to chart.
 */
export function getSpansChartInterval(data: SpansQueryData): string {
  return (
    data.interval ??
    getIntervalOptionsForPageFilter(toPageFilters(data).datetime)[0]!.value
  );
}

/**
 * Builds the query params for the events-stats timeseries request, reusing
 * the same query/page-filter params already built for the events table
 * fetch and swapping in the aggregate fields as the y-axis.
 *
 * A grouped query charts the way Explore does: `field` carries the grouping
 * columns, which is what makes the endpoint break the result into a series
 * per group, and `topEvents` keeps only the leading few. An ungrouped query
 * drops `field` and `sort` instead — the endpoint groups by whatever `field`
 * it is given, so passing the table's columns along would split a plain total
 * into a series per column value.
 */
export function buildSpansChartQuery(
  eventView: EventView,
  data: SpansQueryData,
  yAxes: string[]
): Query {
  const {
    field: _field,
    sort,
    widths: _widths,
    ...rest
  } = eventView.generateQueryStringObject();

  const interval = getSpansChartInterval(data);

  const groupBy = getChartGroupBy(data);
  if (groupBy.length === 0) {
    return {...rest, yAxis: yAxes, interval};
  }

  // Grouping already spends a series per group, so the chart plots a single
  // aggregate rather than multiplying that out by every y-axis.
  const yAxis = yAxes[0] ?? DEFAULT_AGGREGATE;

  // The endpoint ranks the top groups by `sort`, which has to name one of the
  // fields it was given. The table's sort can name a y-axis this chart leaves
  // out, so send that field too: it ranks the groups without becoming a series
  // of its own, and the legend lists the same groups as the table's rows.
  //
  // Unlike the Explore link, the sort stays in its alias spelling here — the
  // events API is what Explore's own `formatSort` aliases for.
  const sorts = (Array.isArray(sort) ? sort : [sort]).filter(
    (item): item is string => typeof item === 'string' && item !== ''
  );
  const tableFields = eventView.getFields();
  const tableSort = sorts.find(item => findSortedField(item, tableFields));
  const sortedField = tableSort && findSortedField(tableSort, tableFields);
  const fields = Array.from(
    new Set([...groupBy, yAxis, ...(sortedField ? [sortedField] : [])])
  );
  const chartSort = tableSort ?? `-${getAggregateAlias(yAxis)}`;

  return {
    ...rest,
    yAxis: [yAxis],
    interval,
    field: fields,
    sort: chartSort,
    topEvents: String(CHART_TOP_EVENTS),
    // The table below lists these same leading groups, so an "Other" series
    // would be the one line in the legend with no row to read it against.
    excludeOther: '1',
  };
}
