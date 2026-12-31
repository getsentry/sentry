import {useCallback, useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import type {EventsMetaType, EventView} from 'sentry/utils/discover/eventView';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {resolveStoredTraceMetric} from 'sentry/views/dashboards/widgetBuilder/utils/buildTraceMetricAggregate';
import {formatSort} from 'sentry/views/explore/contexts/pageParamsContext/sortBys';
import {useExploreQuerySpeed} from 'sentry/views/explore/hooks/useExploreQuerySpeed';
import type {RPCQueryExtras} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {
  SAMPLING_MODE,
  useProgressiveQuery,
} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {
  AlwaysPresentTraceMetricFields,
  EXEMPLAR_METRIC_TYPE,
  NONE_UNIT,
  OTLP_METRICS_ORIGIN,
} from 'sentry/views/explore/metrics/constants';
import {ingestionDelayedRelativePeriod} from 'sentry/views/explore/metrics/ingestionDelay';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {
  useMetricsFrozenSearch,
  useMetricsFrozenTracePeriod,
} from 'sentry/views/explore/metrics/metricsFrozenContext';
import {
  TraceMetricKnownFieldKey,
  type TraceMetricEventsResponseItem,
} from 'sentry/views/explore/metrics/types';
import {findVirtualTraceMetric} from 'sentry/views/explore/metrics/virtualMetrics';
import {
  useQueryParamsSearch,
  useQueryParamsSortBys,
} from 'sentry/views/explore/queryParams/context';
import {getEventView} from 'sentry/views/insights/common/queries/useDiscover';
import {getStaleTimeForEventView} from 'sentry/views/insights/common/queries/useSpansQuery';
import {INGESTION_DELAY} from 'sentry/views/insights/settings';

interface UseMetricSamplesTableOptions {
  fields: string[];
  limit: number;
  disabled?: boolean;
  ingestionDelaySeconds?: number;
  queryExtras?: RPCQueryExtras;
  requiredQuery?: string;
  staleTime?: number;
  traceMetric?: TraceMetric;
}

interface MetricSamplesQueryOptions extends UseMetricSamplesTableOptions {
  onlyTraced: boolean;
}

interface MetricSamplesTableResult {
  result: {
    data: TraceMetricEventsResponseItem[] | undefined;
    isFetched: boolean;
    isFetching: boolean;
    meta?: EventsMetaType;
  };
  error?: Error;
  eventView?: EventView;
  isError?: boolean;
  isFetching?: boolean;
  isPending?: boolean;
  meta?: EventsMetaType;
}

/** Every field the samples table queries, including the ones it always adds itself. */
export function getMetricSamplesFields(fields: string[]): string[] {
  return Array.from(new Set([...AlwaysPresentTraceMetricFields, ...fields]));
}

/**
 * The samples query has to narrow to the panel's metric itself, which the aggregate
 * query gets for free from its aggregate arguments. Exported so exports of this table
 * filter identically to what the table shows.
 *
 * `onlyTraced` leaves out OTLP rows which aren't part of a trace, see `useMetricSamplesTable`.
 */
export function useMetricSamplesQueryString(
  selectedMetric: TraceMetric | undefined,
  {onlyTraced, requiredQuery}: {onlyTraced: boolean; requiredQuery?: string}
) {
  const userSearch = useQueryParamsSearch();
  const frozenSearch = useMetricsFrozenSearch();

  return useMemo(() => {
    const traceMetric = selectedMetric && resolveStoredTraceMetric(selectedMetric);
    const userQuery = userSearch.formatString();
    const newSearch = requiredQuery
      ? new MutableSearch(
          userQuery ? `${requiredQuery} AND (${userQuery})` : requiredQuery
        )
      : userSearch.copy();

    if (frozenSearch) {
      newSearch.tokens.push(...frozenSearch.tokens);
    }

    if (traceMetric) {
      newSearch.addFilterValue(TraceMetricKnownFieldKey.METRIC_NAME, traceMetric.name);
      if (traceMetric.type === 'distribution') {
        newSearch.addFilterValue(TraceMetricKnownFieldKey.METRIC_TYPE, traceMetric.type);
      } else if (traceMetric.type === 'histogram') {
        // A histogram row holds a whole data point, its exemplars are the samples
        newSearch.addFilterValue(
          TraceMetricKnownFieldKey.METRIC_TYPE,
          EXEMPLAR_METRIC_TYPE
        );
      } else {
        // OTLP metrics, which are never distributions, store the traces of a data point
        // in separate exemplar rows
        newSearch.addFilterValueList(TraceMetricKnownFieldKey.METRIC_TYPE, [
          traceMetric.type,
          EXEMPLAR_METRIC_TYPE,
        ]);
      }
      if (onlyTraced) {
        newSearch.addOp('(');
        newSearch.addFilterValue('has', TraceMetricKnownFieldKey.OLD_SPAN_ID);
        newSearch.addOp('OR');
        newSearch.addFilterValue(
          `!${TraceMetricKnownFieldKey.ORIGIN}`,
          OTLP_METRICS_ORIGIN
        );
        newSearch.addOp(')');
      }
      if (traceMetric.unit && traceMetric.unit !== '-') {
        if (traceMetric.unit !== NONE_UNIT) {
          newSearch.addFilterValue(
            TraceMetricKnownFieldKey.METRIC_UNIT,
            traceMetric.unit
          );
        } else if (traceMetric.unit === NONE_UNIT) {
          newSearch.addOp('(');
          newSearch.addFilterValue('!has', TraceMetricKnownFieldKey.METRIC_UNIT);
          newSearch.addOp('OR');
          newSearch.addFilterValue(TraceMetricKnownFieldKey.METRIC_UNIT, NONE_UNIT);
          newSearch.addOp(')');
        }
      }
    }

    return newSearch.formatString();
  }, [frozenSearch, onlyTraced, requiredQuery, selectedMetric, userSearch]);
}

function useMetricsQueryOptions({
  limit,
  traceMetric,
  fields,
  ingestionDelaySeconds = INGESTION_DELAY,
  onlyTraced,
  referrer,
  queryExtras,
  requiredQuery,
}: {
  fields: string[];
  limit: number;
  onlyTraced: boolean;
  referrer: string;
  ingestionDelaySeconds?: number;
  queryExtras?: RPCQueryExtras;
  requiredQuery?: string;
  traceMetric?: TraceMetric;
}) {
  const organization = useOrganization();
  const frozenTracePeriod = useMetricsFrozenTracePeriod();
  const sortBys = useQueryParamsSortBys();
  const {selection, isReady: pageFiltersReady} = usePageFilters();
  const location = useLocation();

  const attribute = traceMetric && findVirtualTraceMetric(traceMetric)?.attribute;
  const fieldsToUse = useMemo(
    () => getMetricSamplesFields(attribute ? [...fields, attribute] : fields),
    [fields, attribute]
  );
  const sorts = sortBys.map(sort =>
    attribute && sort.field === TraceMetricKnownFieldKey.METRIC_VALUE
      ? {...sort, field: attribute}
      : sort
  );
  const queryString = useMetricSamplesQueryString(traceMetric, {
    onlyTraced,
    requiredQuery,
  });

  const baseDatetime = useMemo(() => {
    const datetime = frozenTracePeriod
      ? {
          start: frozenTracePeriod.start ?? null,
          end: frozenTracePeriod.end ?? null,
          period: frozenTracePeriod.period ?? null,
          utc: selection.datetime.utc,
        }
      : selection.datetime;

    return datetime;
  }, [selection.datetime, frozenTracePeriod]);

  const delayedRelativePeriod = ingestionDelayedRelativePeriod(
    baseDatetime,
    ingestionDelaySeconds
  );

  const pageFilters = {...selection, datetime: baseDatetime};
  const dataset = DiscoverDatasets.TRACEMETRICS;

  const eventView = getEventView(
    queryString,
    fieldsToUse,
    sorts,
    pageFilters,
    dataset,
    pageFilters.projects
  );

  if (queryString) {
    eventView.query = queryString;
  }

  const eventViewPayload = eventView.getEventsAPIPayload(location);

  const orderby = sorts.map(formatSort);

  const params = {
    query: {
      ...eventViewPayload,
      ...(delayedRelativePeriod
        ? {
            start: undefined,
            end: undefined,
            statsPeriod: undefined,
            statsPeriodStart: delayedRelativePeriod.statsPeriodStart,
            statsPeriodEnd: delayedRelativePeriod.statsPeriodEnd,
          }
        : {}),
      orderby: orderby.length > 0 ? orderby : undefined,
      per_page: limit,
      referrer,
      sampling: queryExtras?.samplingMode ?? SAMPLING_MODE.NORMAL,
      caseInsensitive: queryExtras?.caseInsensitive ? '1' : undefined,
      disableAggregateExtrapolation: queryExtras?.disableAggregateExtrapolation
        ? '1'
        : undefined,
    },
    pageFiltersReady,
    eventView,
  };

  const queryOptions = apiOptions.as<{
    data: TraceMetricEventsResponseItem[];
    meta?: EventsMetaType;
  }>()('/organizations/$organizationIdOrSlug/events/', {
    path: {organizationIdOrSlug: organization.slug},
    ...params,
    staleTime: 0,
  });

  return {queryOptions, other: {eventView, pageFiltersReady}};
}

/**
 * Every series of an OTLP metric exports a data point without a trace at the same time, after
 * all of its exemplars were recorded. They would push the exemplars off the table, so they are
 * only shown for metrics which have no samples with a trace. Histograms only ever show their
 * exemplars, so they don't need the second query.
 */
export function useMetricSamplesTable(options: UseMetricSamplesTableOptions) {
  const {disabled, traceMetric} = options;
  const preferTraced = traceMetric?.type === 'counter' || traceMetric?.type === 'gauge';

  const traced = useProgressiveMetricSamples({...options, onlyTraced: preferTraced});
  const showUntraced =
    preferTraced &&
    !disabled &&
    traced.result.isFetched &&
    !traced.isError &&
    !traced.result.data?.length;
  const all = useProgressiveMetricSamples({
    ...options,
    disabled: !showUntraced,
    onlyTraced: false,
  });

  return showUntraced
    ? {...all, onlyTraced: false}
    : {...traced, onlyTraced: preferTraced};
}

function useProgressiveMetricSamples({
  disabled,
  limit,
  traceMetric,
  fields,
  ingestionDelaySeconds,
  onlyTraced,
  queryExtras,
  requiredQuery,
  staleTime,
}: MetricSamplesQueryOptions) {
  const {isReady: querySpeedReady, samplingMode} = useExploreQuerySpeed();
  const canTriggerHighAccuracy = useCallback(
    (result: MetricSamplesTableResult['result']) => {
      const canGoToHigherAccuracyTier = result.meta?.dataScanned === 'partial';
      const hasData = defined(result.data) && result.data.length > 0;
      return !hasData && canGoToHigherAccuracyTier;
    },
    []
  );

  return useProgressiveQuery<typeof useMetricSamplesTableImpl>({
    queryHookImplementation: useMetricSamplesTableImpl, // oxlint-disable-line react/hooks -- useProgressiveQuery takes the query hook as a value and calls it per accuracy tier.
    queryHookArgs: {
      enabled: !disabled && querySpeedReady,
      limit,
      traceMetric,
      fields,
      ingestionDelaySeconds,
      onlyTraced,
      queryExtras,
      requiredQuery,
      staleTime,
    },
    queryOptions: {canTriggerHighAccuracy, samplingMode},
  });
}

function useMetricSamplesTableImpl({
  enabled,
  limit,
  traceMetric,
  fields,
  ingestionDelaySeconds = INGESTION_DELAY,
  onlyTraced,
  queryExtras,
  requiredQuery,
  staleTime,
}: MetricSamplesQueryOptions & {enabled: boolean}): MetricSamplesTableResult {
  const {queryOptions, other} = useMetricsQueryOptions({
    limit,
    traceMetric,
    fields,
    ingestionDelaySeconds,
    onlyTraced,
    referrer: 'api.explore.metric-samples-table',
    queryExtras,
    requiredQuery,
  });

  const result = useQuery({
    ...queryOptions,
    enabled,
    staleTime: staleTime ?? getStaleTimeForEventView(other.eventView),
  });

  return {
    error: result.error ?? undefined,
    isError: result.isError,
    isFetching: result.isFetching,
    isPending: result.isPending,
    meta: result.data?.meta,
    result: {
      data: result.data?.data,
      isFetched: result.isFetched,
      isFetching: result.isFetching,
      meta: result.data?.meta,
    },
    eventView: other?.eventView,
  };
}
