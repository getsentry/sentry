import {Fragment, useMemo} from 'react';
import {useDebouncedValue} from '@tanstack/react-pacer';

import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Confidence} from 'sentry/types/organization';
import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import type {Sort} from 'sentry/utils/discover/fields';
import {getIntervalOptionsForPageFilter} from 'sentry/utils/useChartInterval';
import {useDimensions} from 'sentry/utils/useDimensions';
import {useWidgetErrorCallback} from 'sentry/views/dashboards/contexts/widgetErrorContext';
import type {DashboardFilters, Widget as TWidget} from 'sentry/views/dashboards/types';
import {DisplayType} from 'sentry/views/dashboards/types';
import {usesTimeSeriesData, widgetFetchesOwnData} from 'sentry/views/dashboards/utils';
import type {WidgetTimeSeries} from 'sentry/views/dashboards/utils/transformTimeSeriesResponse';
import type {
  HeatMapSeries,
  TabularColumn,
} from 'sentry/views/dashboards/widgets/common/types';
import {HEATMAP_RESIZE_DEBOUNCE_MS} from 'sentry/views/dashboards/widgets/heatMapWidget/settings';
import {calculateHeatMapBucketDimensions} from 'sentry/views/dashboards/widgets/heatMapWidget/utils/calculateHeatMapBucketDimensions';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';

import WidgetCardChart from './chart';
import {WidgetCardDataLoader} from './widgetCardDataLoader';

type Props = {
  selection: PageFilters;
  widget: TWidget;
  dashboardFilters?: DashboardFilters;
  disableTableActions?: boolean;
  minTableColumnWidth?: number;
  noPadding?: boolean;
  onDataFetchStart?: () => void;
  onDataFetched?: (results: {
    confidence?: Confidence;
    dataScanned?: 'full' | 'partial';
    isSampled?: boolean | null;
    pageLinks?: string;
    sampleCount?: number;
    tableResults?: TableDataWithTitle[];
    timeseriesResults?: WidgetTimeSeries[];
  }) => void;
  onWidgetTableResizeColumn?: (columns: TabularColumn[]) => void;
  onWidgetTableSort?: (sort: Sort) => void;
  showEmptyNumberAsNoValue?: boolean;
  showLoadingText?: boolean;
  tableItemLimit?: number;
  widgetInterval?: string;
  windowWidth?: number;
};

function getErrorOrEmptyMessage(
  errorMessage: string | undefined,
  timeseriesResults: WidgetTimeSeries[] | undefined,
  tableResults: TableDataWithTitle[] | undefined,
  heatmapResults: HeatMapSeries | undefined,
  widgetType: DisplayType
) {
  if (widgetFetchesOwnData(widgetType)) {
    return;
  }

  // Heat maps return a single series object rather than table/timeseries rows.
  if (widgetType === DisplayType.HEATMAP) {
    return errorMessage
      ? errorMessage
      : heatmapResults === undefined || heatmapResults.values.length === 0
        ? t('No data found')
        : undefined;
  }

  // non-chart widgets need to look at tableResults
  const results = usesTimeSeriesData(widgetType) ? timeseriesResults : tableResults;

  return errorMessage
    ? errorMessage
    : results === undefined || results?.length === 0
      ? t('No data found')
      : undefined;
}

function WidgetCardDataLoaderView({
  selection,
  widget,
  dashboardFilters,
  tableItemLimit,
  windowWidth,
  onDataFetched,
  noPadding,
  minTableColumnWidth,
  onDataFetchStart,
  showLoadingText,
  showEmptyNumberAsNoValue,
  onWidgetTableSort,
  onWidgetTableResizeColumn,
  disableTableActions,
  onWidgetError,
  resolvedWidgetInterval,
  yBuckets,
}: Props & {
  onWidgetError: ReturnType<typeof useWidgetErrorCallback>;
  resolvedWidgetInterval: string | undefined;
  yBuckets: number | undefined;
}) {
  return (
    <WidgetCardDataLoader
      widget={widget}
      selection={selection}
      dashboardFilters={dashboardFilters}
      onDataFetched={onDataFetched}
      onDataFetchStart={onDataFetchStart}
      tableItemLimit={tableItemLimit}
      widgetInterval={resolvedWidgetInterval}
      yBuckets={yBuckets}
    >
      {({tableResults, timeseriesResults, heatmapResults, errorMessage, loading}) => {
        const errorOrEmptyMessage = loading
          ? errorMessage
          : getErrorOrEmptyMessage(
              errorMessage,
              timeseriesResults,
              tableResults,
              heatmapResults,
              widget.displayType
            );

        if (errorOrEmptyMessage) {
          if (
            typeof errorOrEmptyMessage === 'string' &&
            errorOrEmptyMessage !== t('No data found') &&
            onWidgetError
          ) {
            onWidgetError(widget, errorOrEmptyMessage);
          }

          return <Widget.WidgetError error={errorOrEmptyMessage} />;
        }

        return (
          <Fragment>
            <WidgetCardChart
              tableResults={tableResults}
              heatmapResults={heatmapResults}
              errorMessage={errorOrEmptyMessage}
              loading={loading}
              widget={widget}
              selection={selection}
              windowWidth={windowWidth}
              noPadding={noPadding}
              minTableColumnWidth={minTableColumnWidth}
              showLoadingText={showLoadingText}
              showEmptyNumberAsNoValue={showEmptyNumberAsNoValue}
              onWidgetTableSort={onWidgetTableSort}
              onWidgetTableResizeColumn={onWidgetTableResizeColumn}
              disableTableActions={disableTableActions}
              dashboardFilters={dashboardFilters}
            />
          </Fragment>
        );
      }}
    </WidgetCardDataLoader>
  );
}

export function WidgetCardChartContainer({
  selection,
  widget,
  dashboardFilters,
  tableItemLimit,
  windowWidth,
  onDataFetched,
  noPadding,
  minTableColumnWidth,
  onDataFetchStart,
  showLoadingText,
  showEmptyNumberAsNoValue,
  onWidgetTableSort,
  onWidgetTableResizeColumn,
  disableTableActions,
  widgetInterval,
}: Props) {
  const onWidgetError = useWidgetErrorCallback();

  const isHeatmap = widget.displayType === DisplayType.HEATMAP;

  const dataLoaderProps = {
    selection,
    widget,
    dashboardFilters,
    tableItemLimit,
    windowWidth,
    onDataFetched,
    noPadding,
    minTableColumnWidth,
    onDataFetchStart,
    showLoadingText,
    showEmptyNumberAsNoValue,
    onWidgetTableSort,
    onWidgetTableResizeColumn,
    disableTableActions,
    onWidgetError,
  };

  // Heat maps size their request from the rendered dimensions, so they go
  // through a measured wrapper that resolves the bucket interval/count before
  // the query fires. Everything else doesn't need to be measured.
  if (isHeatmap) {
    return (
      <HeatmapMeasuredArea selection={selection}>
        {({widgetInterval: heatmapInterval, yBuckets}) => (
          <WidgetCardDataLoaderView
            {...dataLoaderProps}
            resolvedWidgetInterval={heatmapInterval}
            yBuckets={yBuckets}
          />
        )}
      </HeatmapMeasuredArea>
    );
  }

  return (
    <WidgetCardDataLoaderView
      {...dataLoaderProps}
      resolvedWidgetInterval={widgetInterval}
      yBuckets={undefined}
    />
  );
}

/**
 * Measures its rendered size and resolves the heat map's X-axis interval and
 * Y-axis bucket count from it, passing them to `children`. Keeping this in a
 * dedicated component means the measuring hook only runs for heat maps.
 */
function HeatmapMeasuredArea({
  selection,
  children,
}: {
  children: (params: {
    widgetInterval: string | undefined;
    yBuckets: number | undefined;
  }) => React.ReactNode;
  selection: PageFilters;
}) {
  const {ref: chartAreaRef, width, height} = useDimensions();
  // Keep the same object between renders so the debounce only sees real changes
  const dimensions = useMemo(() => ({width, height}), [width, height]);
  // A leading update keeps the first usable measurement fast; mid-resize churn
  // collapses into a single trailing update once the drag settles.
  const [debouncedDimensions] = useDebouncedValue(dimensions, {
    wait: HEATMAP_RESIZE_DEBOUNCE_MS,
    // The initial zero-sized value must not consume the leading execution.
    leading: dimensions.width > 0 && dimensions.height > 0,
  });

  // Returns null until the container is measured, which keeps the query
  // disabled (no interval/yBuckets) until layout settles.
  const bucketDimensions = calculateHeatMapBucketDimensions(
    selection,
    debouncedDimensions,
    getIntervalOptionsForPageFilter(selection.datetime).map(option => option.value)
  );

  return (
    <Container ref={chartAreaRef} height="100%" width="100%">
      {children({
        widgetInterval: bucketDimensions?.interval,
        yBuckets: bucketDimensions?.yBuckets,
      })}
    </Container>
  );
}
