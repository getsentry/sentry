import {Expression} from 'sentry/components/arithmeticBuilder/expression';
import {isTokenFunction} from 'sentry/components/arithmeticBuilder/token';
import type {QuerySpeed} from 'sentry/components/querySpeedMenu';
import {MutableSearch} from 'sentry/components/searchSyntax/mutableSearch';
import type {PageFilters} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import type {EventsMetaType, MetaType} from 'sentry/utils/discover/eventView';
import {
  DurationUnit,
  FractionUnit,
  parseFunction,
  RateUnit,
  SizeUnit,
  stripEquationPrefix,
  type ColumnType,
  type Sort,
} from 'sentry/utils/discover/fields';
import {decodeSorts} from 'sentry/utils/queryString';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import type {SavedQuery} from 'sentry/views/explore/hooks/useGetSavedQueries';
import {isGroupBy, type GroupBy} from 'sentry/views/explore/queryParams/groupBy';
import {
  parseVisualize,
  VisualizeFunction,
} from 'sentry/views/explore/queryParams/visualize';

import {DEFAULT_YAXIS_BY_TYPE, NONE_UNIT} from './constants';
import {
  defaultMetricQuery,
  encodeMetricQueryParams,
  type TraceMetric,
  type BaseMetricQuery,
} from './metricQuery';
import {normalizeFunctionToken} from './parseAggregateExpression';
import {parseMetricAggregate} from './parseMetricsAggregate';
import {
  isTraceMetricTypeValue,
  TraceMetricKnownFieldKey,
  type SampleTableColumnKey,
} from './types';
import {findVirtualTraceMetric} from './virtualMetrics';

/**
 * The stored metric a selected metric reads: a virtual metric's source, or the
 * metric itself.
 */
export function resolveStoredTraceMetric(metric: TraceMetric): TraceMetric {
  const source = findVirtualTraceMetric(metric)?.source;
  return source
    ? {name: source.name, type: source.type, unit: source.unit ?? NONE_UNIT}
    : metric;
}

export function makeMetricsPathname({
  organizationSlug,
  path,
}: {
  organizationSlug: string;
  path: string;
}) {
  return normalizeUrl(`/organizations/${organizationSlug}/explore/metrics${path}`);
}

export function createTraceMetricEventsFilter(traceMetrics: TraceMetric[]): string {
  const search = new MutableSearch('');
  traceMetrics.map(resolveStoredTraceMetric).forEach((traceMetric, index) => {
    // Open the parentheses around this tracemetric filter
    search.addOp('(');

    search.addFilterValue('metric.name', traceMetric.name);
    search.addFilterValue('metric.type', traceMetric.type);
    const metricUnit =
      traceMetric.unit && traceMetric.unit !== '-' ? traceMetric.unit : NONE_UNIT;
    const addNoneOperators = metricUnit === NONE_UNIT;
    if (addNoneOperators) {
      search.addOp('(');
      search.addFilterValue('!has', 'metric.unit');
      search.addOp('OR');
    }

    search.addFilterValue('metric.unit', metricUnit);

    if (addNoneOperators) {
      search.addOp(')');
    }

    // Close the parentheses around this tracemetric filter
    search.addOp(')');

    // Add the OR operator between this tracemetric filter and the next one
    if (index < traceMetrics.length - 1) {
      search.addOp('OR');
    }
  });

  return search.toString();
}

/**
 * Creates a filter string for co-occurring attributes based on a metric name.
 * This filter is used to narrow down attribute keys to only those that co-occur
 * with the specified metric.
 */
export function createTraceMetricFilter(
  traceMetric: TraceMetric | undefined
): string | undefined {
  return traceMetric?.name
    ? MutableSearch.fromQueryObject({
        [`sentry._internal.cooccuring.name.${resolveStoredTraceMetric(traceMetric).name}`]:
          ['true'],
      }).formatString()
    : undefined;
}

/**
 * Splits a metrics query string into the structured metric identity and the
 * remaining attribute predicate. The identity rides as metric.name/metric.type/
 * metric.unit filter tokens (samples-mode form, e.g. what Ask Seer returns for a
 * metrics query). Returns `metric: undefined` and the query untouched when the
 * identity isn't present, so callers can ignore it.
 */
/**
 * Removes any metric.name/metric.type/metric.unit identity tokens from a query,
 * whether or not they form a complete metric. Use when the metric has been
 * adopted onto the panel so no stale identity filters linger in the query.
 */
export function stripTraceMetricTokens(query: string): string {
  const search = new MutableSearch(query);
  search.removeFilter(TraceMetricKnownFieldKey.METRIC_NAME);
  search.removeFilter(TraceMetricKnownFieldKey.METRIC_TYPE);
  search.removeFilter(TraceMetricKnownFieldKey.METRIC_UNIT);
  return search.formatString();
}

export function parseTraceMetricFromQuery(query: string): {
  metric: TraceMetric | undefined;
  rest: string;
} {
  const search = new MutableSearch(query);
  const name = search.getFilterValues(TraceMetricKnownFieldKey.METRIC_NAME)[0];
  const type = search.getFilterValues(TraceMetricKnownFieldKey.METRIC_TYPE)[0];
  const unit = search.getFilterValues(TraceMetricKnownFieldKey.METRIC_UNIT)[0];
  if (!name || !type || !isTraceMetricTypeValue(type)) {
    return {metric: undefined, rest: query};
  }
  return {
    metric: {name, type, unit: unit ?? NONE_UNIT},
    rest: stripTraceMetricTokens(query),
  };
}

export function hasDisplayMetricUnit(metricUnit?: string | null): metricUnit is string {
  return !!metricUnit && metricUnit !== '-' && metricUnit !== NONE_UNIT;
}

export function makeMetricSelectValue(metric: TraceMetric): string {
  // Coerce '-' to NONE_UNIT because we do not want to allow the UI to query '-' as a unit, it's a catch-all
  // that queries for all metrics with the same name and type regardless of the unit. These should be kept separate for now.
  return `${metric.name}||${metric.type}||${defined(metric.unit) && metric.unit !== '-' ? metric.unit : NONE_UNIT}`;
}

export function getMetricsUnit(
  meta: MetaType | EventsMetaType,
  field: string
): string | undefined {
  const unitFromField = meta?.units?.[field];

  if (field.startsWith('per_second(')) {
    return RateUnit.PER_SECOND;
  }
  if (field.startsWith('per_minute(')) {
    return RateUnit.PER_MINUTE;
  }
  return unitFromField;
}

type BaseGetMetricsUrlParams = {
  id?: number;
  interval?: string;
  metricQueries?: BaseMetricQuery[];
  queryPriority?: QuerySpeed;
  referrer?: string;
  selection?: PageFilters;
  title?: string;
};

export function getMetricsUrl(
  params: BaseGetMetricsUrlParams & {organization: Organization}
): string;
export function getMetricsUrl(
  params: BaseGetMetricsUrlParams & {organization: string}
): string;
export function getMetricsUrl({
  organization,
  selection,
  metricQueries,
  id,
  interval,
  queryPriority,
  referrer,
  title,
}: BaseGetMetricsUrlParams & {organization: Organization | string}) {
  const {start, end, period: statsPeriod, utc} = selection?.datetime ?? {};
  const {environments, projects} = selection ?? {};

  const queryParams = {
    // Pass empty string when projects is empty to preserve "My Projects" selection in URL
    project: projects?.length === 0 ? '' : projects,
    environment: environments,
    statsPeriod,
    start,
    end,
    utc,
    metric: metricQueries?.map(metricQuery => encodeMetricQueryParams(metricQuery)),
    id,
    interval,
    queryPriority,
    referrer,
    title,
  };

  const orgSlug = typeof organization === 'string' ? organization : organization.slug;
  return (
    makeMetricsPathname({organizationSlug: orgSlug, path: '/'}) +
    `?${qs.stringify(queryParams, {skipNull: true})}`
  );
}

export function getMetricsUrlFromSavedQueryUrl({
  savedQuery,
  organization,
}: {
  organization: Organization;
  savedQuery: SavedQuery;
}): string {
  const metricQueries: BaseMetricQuery[] = savedQuery.query.map(queryItem => {
    const defaultQuery = defaultMetricQuery();

    const visualizes =
      queryItem.aggregateField?.flatMap(field => parseVisualize(field)) || [];

    const groupBys = queryItem.aggregateField?.filter<GroupBy>(isGroupBy) || [];

    const aggregateFields = [...visualizes, ...groupBys];

    const hasAggregateOrderby = defined(queryItem.aggregateOrderby);
    let aggregateSortBys: Sort[] | undefined;
    if (hasAggregateOrderby) {
      aggregateSortBys = queryItem.aggregateOrderby
        ? decodeSorts(queryItem.aggregateOrderby)
        : undefined;
    } else if (queryItem.orderby) {
      aggregateSortBys = decodeSorts(queryItem.orderby);
    }

    const sortBys =
      hasAggregateOrderby && queryItem.orderby
        ? decodeSorts(queryItem.orderby)
        : undefined;

    return {
      ...defaultQuery,
      metric: queryItem.metric ?? defaultQuery.metric,
      queryParams: defaultQuery.queryParams.replace({
        mode: queryItem.mode,
        query: queryItem.query,
        aggregateFields,
        aggregateSortBys,
        sortBys,
      }),
    };
  });

  return getMetricsUrl({
    organization,
    metricQueries,
    title: savedQuery.name,
    id: savedQuery.id,
    interval: savedQuery.interval,
    selection: {
      datetime: {
        end: savedQuery.end ?? null,
        period: savedQuery.statsPeriod ?? null,
        start: savedQuery.start ?? null,
        utc: null,
      },
      environments: savedQuery.environment ? [...savedQuery.environment] : [],
      projects: savedQuery.projects ? [...savedQuery.projects] : [],
    },
  });
}

export function getMetricTableColumnType(
  column: SampleTableColumnKey
): 'value' | 'metric_value' {
  if (column === TraceMetricKnownFieldKey.METRIC_VALUE) {
    return 'metric_value'; // Special cased for headers and rendering usually.
  }
  return 'value';
}

export function makeMetricsAggregate({
  aggregate,
  traceMetric,
  attribute,
}: {
  aggregate: string;
  traceMetric: TraceMetric;
  attribute?: string;
}) {
  // A virtual metric reads its attribute off the stored metric it lives on.
  const metric = resolveStoredTraceMetric(traceMetric);
  const args = [
    attribute ?? findVirtualTraceMetric(traceMetric)?.attribute ?? 'value',
    metric.name,
    metric.type,
    metric.unit ?? NONE_UNIT,
  ];
  return `${aggregate}(${args.join(',')})`;
}

/**
 * Qualifies a bare aggregate with the metric it measures. Callers outside the
 * Metrics UI -- Seer, in particular -- name a y-axis the short way, as
 * `p95(value)`; Explore only recognises the fully qualified spelling that
 * carries the metric's name, type and unit. An unparseable y-axis is left
 * alone rather than guessed at.
 */
export function getMetricYAxis(yAxis: string, traceMetric: TraceMetric): string {
  const visualize = new VisualizeFunction(yAxis);
  const aggregate = visualize.parsedFunction?.name;
  if (!aggregate) {
    return yAxis;
  }

  return makeMetricsAggregate({aggregate, traceMetric});
}

/** The aggregate the Metrics UI opens with, which varies by metric type. */
export function getDefaultMetricYAxis(traceMetric: TraceMetric): string {
  return makeMetricsAggregate({
    aggregate: DEFAULT_YAXIS_BY_TYPE[traceMetric.type] ?? 'sum',
    traceMetric,
  });
}

export function updateVisualizeYAxis(
  visualize: VisualizeFunction,
  aggregate: string,
  traceMetric: TraceMetric
): VisualizeFunction {
  return visualize.replace({
    yAxis: makeMetricsAggregate({aggregate, traceMetric}),
    chartType: undefined,
  });
}

export function isEmptyTraceMetric(traceMetric: TraceMetric): boolean {
  return traceMetric.name === '';
}

export function isCompleteTraceMetric(traceMetric: TraceMetric): boolean {
  return Boolean(traceMetric.name && traceMetric.type);
}

const DURATION_UNIT_VALUES = new Set<string>(Object.values(DurationUnit));
const SIZE_UNIT_VALUES = new Set<string>(Object.values(SizeUnit));
const FRACTION_UNIT_VALUES = new Set<string>(Object.values(FractionUnit));

/**
 * Maps a metric unit (from TraceMetric.unit) to the ColumnType and
 * unit string that the discover FieldRenderer system expects.
 *
 * The backend can't infer units for the raw `value` field in events
 * responses, so the frontend must do this mapping based on the selected
 * metric's unit.
 */
export function mapMetricUnitToFieldType(metricUnit: string | null | undefined): {
  fieldType: ColumnType;
  unit: string | undefined;
} {
  if (!metricUnit || metricUnit === '-') {
    return {fieldType: 'number', unit: undefined};
  }
  if (DURATION_UNIT_VALUES.has(metricUnit)) {
    return {fieldType: 'duration', unit: metricUnit};
  }
  if (SIZE_UNIT_VALUES.has(metricUnit)) {
    return {fieldType: 'size', unit: metricUnit};
  }
  if (FRACTION_UNIT_VALUES.has(metricUnit)) {
    return {fieldType: 'percentage', unit: metricUnit};
  }
  return {fieldType: 'number', unit: undefined};
}

/**
 * Takes an equation and returns a filter that looks for all metric events
 * that are used in the equation.
 */
export function getEquationMetricsTotalFilter(equation: string) {
  const expression = new Expression(stripEquationPrefix(equation));
  const aggregatesUsed = expression.tokens
    .filter(isTokenFunction)
    .map(token => normalizeFunctionToken(token).plainAggregate);

  return getAggregatesMetricsTotalFilter(aggregatesUsed);
}

export function getAggregatesMetricsTotalFilter(aggregates: string[]) {
  const filters = aggregates
    .map(aggregate => {
      const traceMetric = resolveStoredTraceMetric(
        parseMetricAggregate(aggregate).traceMetric
      );
      if (!traceMetric.name || !traceMetric.type) {
        return null;
      }

      // The backend reads a '-' unit in an aggregate as any unit, so the total must not filter by unit.
      if (parseFunction(aggregate)?.arguments.at(-1) === '-') {
        const search = new MutableSearch('');
        search.addOp('(');
        search.addFilterValue('metric.name', traceMetric.name);
        search.addFilterValue('metric.type', traceMetric.type);
        search.addOp(')');
        return search.toString();
      }

      return createTraceMetricEventsFilter([traceMetric]);
    })
    .filter(defined);

  return [...new Set(filters)].join(' OR ');
}
