import {useEffect, useMemo, useRef} from 'react';
import cloneDeep from 'lodash/cloneDeep';
import trimStart from 'lodash/trimStart';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {PageFilters} from 'sentry/types/core';
import type {Confidence} from 'sentry/types/organization';
import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import {isAggregateField} from 'sentry/utils/discover/fields';
import {TOP_N} from 'sentry/utils/discover/types';
import type {IngestionMeta} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useIsWidgetInViewport} from 'sentry/views/dashboards/contexts/widgetViewportContext';
import type {DatasetConfig} from 'sentry/views/dashboards/datasetConfig/base';
import {useDashboardSamplingMode} from 'sentry/views/dashboards/hooks/useDashboardQueryPriority';
import type {DashboardFilters, Widget} from 'sentry/views/dashboards/types';
import {DEFAULT_TABLE_LIMIT, DisplayType} from 'sentry/views/dashboards/types';
import {
  dashboardFiltersToString,
  usesTimeSeriesData,
} from 'sentry/views/dashboards/utils';
import type {WidgetTimeSeries} from 'sentry/views/dashboards/utils/transformTimeSeriesResponse';
import {withGlobalFilterFallback} from 'sentry/views/dashboards/utils/withGlobalFilterFallback';
import type {HeatMapSeries} from 'sentry/views/dashboards/widgets/common/types';
import type {SamplingMode} from 'sentry/views/explore/hooks/useProgressiveQuery';

import {createBreakdownTotalWidget, getBreakdownTotalValue} from './breakdownTotal';

export function getReferrer(displayType: DisplayType) {
  let referrer = '';

  if (displayType === DisplayType.TABLE) {
    referrer = 'api.dashboards.tablewidget';
  } else if (displayType === DisplayType.BIG_NUMBER) {
    referrer = 'api.dashboards.bignumberwidget';
  } else {
    referrer = `api.dashboards.widget.${displayType}-chart`;
  }

  return referrer;
}

export type OnDataFetchedProps = {
  /**
   * Ungrouped period total of a breakdown legend widget. `undefined` when the
   * widget has no single total or it hasn't loaded yet.
   */
  breakdownTotal?: number | null;
  confidence?: Confidence;
  dataScanned?: 'full' | 'partial';
  heatmapResults?: HeatMapSeries;
  isProgressivelyLoading?: boolean;
  isSampled?: boolean | null;
  pageLinks?: string;
  sampleCount?: number;
  tableResults?: TableDataWithTitle[];
  timeseriesResults?: WidgetTimeSeries[];
  totalCount?: string;
};

export type GenericWidgetQueriesResult = {
  loading: boolean;
  confidence?: Confidence;
  dataScanned?: 'full' | 'partial';
  errorMessage?: string;
  heatmapResults?: HeatMapSeries;
  ingestion?: IngestionMeta;
  isProgressivelyLoading?: boolean;
  isSampled?: boolean | null;
  pageLinks?: string;
  sampleCount?: number;
  tableResults?: TableDataWithTitle[];
  timeseriesInterval?: string;
  timeseriesResults?: WidgetTimeSeries[];
  totalCount?: string;
};

/**
 * Result type for hook-based queries.
 */
export type HookWidgetQueryResult = GenericWidgetQueriesResult & {
  /**
   * Raw API responses. Keeps its reference until a response changes, which
   * genericWidgetQueries.tsx uses to call onDataFetched once per new response.
   */
  rawData: any[];
};

type UseGenericWidgetQueriesProps<SeriesResponse, TableResponse> = {
  config: DatasetConfig<SeriesResponse, TableResponse>;
  widget: Widget;
  // Match the table query's string filters regardless of case
  caseInsensitive?: boolean;
  cursor?: string;
  dashboardFilters?: DashboardFilters;
  limit?: number;
  loading?: boolean;
  onDataFetchStart?: () => void;
  onDataFetched?: ({
    tableResults,
    timeseriesResults,
    pageLinks,
  }: OnDataFetchedProps) => void;
  samplingMode?: SamplingMode;
  // Optional selection override - if not provided, usePageFilters hook will be used
  // This is needed for the widget viewer modal where local zoom state (modalSelection)
  // needs to override global PageFiltersStore
  selection?: PageFilters;
  // Skips adding parens before applying dashboard filters
  // Used for datasets that do not support parens/boolean logic
  skipDashboardFilterParens?: boolean;
  // Optional override for the widget interval (e.g., '1m', '5m', '1h')
  // If not provided, widget interval will be calculated automatically
  widgetInterval?: string;
  // Number of buckets to slice a non-time axis into. Used by heat maps for the
  // Y-axis bucket count, derived from the rendered chart height.
  yBuckets?: number;
};

/**
 * Creates a table widget variant for fetching breakdown totals.
 * Used when legendType is 'breakdown' to fetch aggregate values for the legend.
 */
function createBreakdownTableWidgetFromTimeSeriesWidget(widget: Widget): Widget {
  const queries = widget.queries.map(query => {
    const aggregates = [...(query.aggregates ?? [])];
    const columns = [...(query.columns ?? [])];

    if (query.orderby) {
      // TODO: table requests uses `eventViewFromWidget`, which does not automatically add orderby's to the fields to prevent the error
      // `orderby must also be in the selected columns or groupby`
      const orderbyField = trimStart(query.orderby, '-');
      if (isAggregateField(orderbyField) && !aggregates.includes(orderbyField)) {
        aggregates.push(orderbyField);
      }
      if (!isAggregateField(orderbyField) && !columns.includes(orderbyField)) {
        columns.push(orderbyField);
      }
    }
    return {...query, fields: [...columns, ...aggregates], aggregates, columns};
  });

  return {
    ...widget,
    displayType: DisplayType.TABLE,
    limit: widget.limit ?? TOP_N,
    queries,
  };
}

export function useGenericWidgetQueries<SeriesResponse, TableResponse>(
  props: UseGenericWidgetQueriesProps<SeriesResponse, TableResponse>
): GenericWidgetQueriesResult {
  const {
    config,
    widget,
    caseInsensitive,
    cursor,
    dashboardFilters,
    limit,
    loading: propsLoading,
    onDataFetchStart,
    onDataFetched,
    samplingMode,
    selection: propsSelection,
    skipDashboardFilterParens,
    widgetInterval,
    yBuckets,
  } = props;

  const organization = useOrganization();
  const hookPageFilters = usePageFilters();
  const dashboardSamplingMode = useDashboardSamplingMode(samplingMode);
  const isInViewport = useIsWidgetInViewport();
  const canFetch = !propsLoading && isInViewport;

  // Use override selection if provided (for modal zoom), otherwise use hook
  const selection = propsSelection ?? hookPageFilters.selection;

  const isHeatmap = widget.displayType === DisplayType.HEATMAP;
  const isTimeSeriesData = usesTimeSeriesData(widget.displayType);

  const enableSeriesHook = isTimeSeriesData && canFetch;
  // Heat maps aren't time-series but fetch via the heat map hook, not the table
  // hook — so exclude them here to avoid firing a redundant table query.
  const enableTableHook = !isTimeSeriesData && !isHeatmap && canFetch;
  const needsBreakdownTable = isTimeSeriesData && widget.legendType === 'breakdown';

  const tableWidget = useMemo(
    () =>
      needsBreakdownTable
        ? createBreakdownTableWidgetFromTimeSeriesWidget(widget)
        : widget,
    [needsBreakdownTable, widget]
  );

  const breakdownTotalWidget = useMemo(
    () => (needsBreakdownTable ? createBreakdownTotalWidget(widget) : null),
    [needsBreakdownTable, widget]
  );

  // oxlint-disable-next-line react/hooks -- Optional per-dataset query hook; the config prop must not change for a mounted card.
  const hookSeriesResults = config.useSeriesQuery?.({
    widget,
    organization,
    pageFilters: selection,
    dashboardFilters,
    skipDashboardFilterParens,
    samplingMode: dashboardSamplingMode,
    enabled: enableSeriesHook,
    limit,
    cursor,
    widgetInterval,
  });

  // oxlint-disable-next-line react/hooks -- Optional per-dataset query hook; the config prop must not change for a mounted card.
  const hookTableResults = config.useTableQuery?.({
    widget: tableWidget,
    organization,
    pageFilters: selection,
    dashboardFilters,
    skipDashboardFilterParens,
    samplingMode: dashboardSamplingMode,
    enabled: enableTableHook || (enableSeriesHook && needsBreakdownTable),
    limit: limit ?? DEFAULT_TABLE_LIMIT,
    cursor,
    caseInsensitive,
    widgetInterval,
  });

  // oxlint-disable-next-line react/hooks -- Optional per-dataset query hook; the config prop must not change for a mounted card.
  const hookBreakdownTotalResults = config.useTableQuery?.({
    widget: breakdownTotalWidget ?? tableWidget,
    organization,
    pageFilters: selection,
    dashboardFilters,
    skipDashboardFilterParens,
    samplingMode: dashboardSamplingMode,
    enabled: enableSeriesHook && breakdownTotalWidget !== null,
    limit: 1,
    widgetInterval,
  });

  const breakdownTotal = breakdownTotalWidget
    ? getBreakdownTotalValue(
        breakdownTotalWidget,
        hookBreakdownTotalResults?.tableResults
      )
    : undefined;

  // oxlint-disable-next-line react/hooks -- Optional per-dataset query hook; the config prop must not change for a mounted card.
  const hookHeatmapResults = config.useHeatmapQuery?.({
    widget,
    organization,
    pageFilters: selection,
    dashboardFilters,
    skipDashboardFilterParens,
    enabled: isHeatmap && canFetch,
    samplingMode: dashboardSamplingMode,
    widgetInterval,
    yBuckets,
  });

  const hookResults = isHeatmap
    ? hookHeatmapResults
    : isTimeSeriesData
      ? hookSeriesResults
      : hookTableResults;

  // Track previous raw data to detect when new data arrives
  const prevRawDataRef = useRef<any[] | undefined>(undefined);
  const prevBreakdownTotalRef = useRef<number | null | undefined>(undefined);
  // Track previous loading state to detect when fetching starts
  const prevLoadingRef = useRef(false);

  // Call onDataFetchStart when loading begins
  useEffect(() => {
    const isLoadingNow = hookResults?.loading ?? false;

    // Detect transition from not loading to loading (fetch start)
    if (isLoadingNow && !prevLoadingRef.current) {
      onDataFetchStart?.();
    }

    prevLoadingRef.current = isLoadingNow;
  }, [hookResults?.loading, onDataFetchStart]);

  // Call onDataFetched when the hook returns new data
  useEffect(() => {
    if (!hookResults?.rawData) {
      return;
    }

    // Only process if this is new data (not initial mount). The breakdown total
    // loads separately, so its arrival also re-reports the time series data.
    if (
      hookResults.rawData === prevRawDataRef.current &&
      breakdownTotal === prevBreakdownTotalRef.current
    ) {
      return;
    }

    prevRawDataRef.current = hookResults.rawData;
    prevBreakdownTotalRef.current = breakdownTotal;

    if (isHeatmap) {
      onDataFetched?.({heatmapResults: (hookResults as any).heatmapResults});
    } else if (isTimeSeriesData) {
      // Call onDataFetched with transformed results
      onDataFetched?.({
        timeseriesResults: (hookResults as any).timeseriesResults,
        confidence: hookResults.confidence,
        dataScanned: hookResults.dataScanned,
        isSampled: hookResults.isSampled,
        sampleCount: hookResults.sampleCount,
        breakdownTotal,
      });
    } else {
      onDataFetched?.({
        tableResults: (hookResults as any).tableResults,
        pageLinks: (hookResults as any).pageLinks,
        totalCount: hookResults.totalCount,
      });
    }
  }, [breakdownTotal, hookResults, isHeatmap, isTimeSeriesData, onDataFetched]);

  // Return hook results, with a fallback for the loading state
  const baseResults = hookResults ?? {loading: true, rawData: []};

  if (!needsBreakdownTable) {
    return baseResults;
  }

  return {
    ...baseResults,
    loading: baseResults.loading || (hookTableResults?.loading ?? false),
    tableResults: hookTableResults?.tableResults,
    errorMessage: baseResults.errorMessage || hookTableResults?.errorMessage || undefined,
  };
}

function cleanWidgetForRequest(widget: Widget): Widget {
  const _widget = cloneDeep(widget);
  _widget.queries.forEach(query => {
    query.aggregates = query.aggregates.filter(field => !!field && field !== 'equation|');
    query.columns = query.columns.filter(field => !!field && field !== 'equation|');
  });

  return _widget;
}

/**
 * Helper to apply dashboard filters and clean widget for API request.
 */
export function applyDashboardFiltersToWidget(
  widget: Widget,
  dashboardFilters?: DashboardFilters,
  skipParens?: boolean
): Widget {
  let processedWidget = widget;

  if (dashboardFilters) {
    const filtered = cloneDeep(widget);

    filtered.queries.forEach(query => {
      const dashboardFilterConditions = dashboardFiltersToString(
        withGlobalFilterFallback(dashboardFilters, query.globalFilterFallback),
        filtered.widgetType
      );
      if (dashboardFilterConditions) {
        if (query.conditions && !skipParens) {
          query.conditions = `(${query.conditions})`;
        }
        query.conditions = `${query.conditions} ${dashboardFilterConditions}`;
      }
    });

    processedWidget = filtered;
  }

  return cleanWidgetForRequest(processedWidget);
}
