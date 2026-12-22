import {Fragment, memo, useMemo} from 'react';
import {Link, useLocation} from 'react-router';
import {IconArrow} from '@sentry/icons/arrow';
import isEqual from 'lodash/isEqual';

import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack, type ContainerProps} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';
import {Tooltip} from '@sentry/scraps/tooltip';

import type {
  AnnotationClickHandler,
  AnnotationCount,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {
  ChartLayersControl,
  type ChartLayersControlProps,
} from 'sentry/components/charts/chartLayersControl';
import {
  DroppedDataFilterNote,
  type DroppedDataFilterNoteProps,
} from 'sentry/components/droppedData/droppedDataFilterNote';
import type {DroppedDataProps} from 'sentry/components/droppedData/types';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {EChartDataZoomHandler} from 'sentry/types/echarts';
import type {Confidence} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import {isAggregateField} from 'sentry/utils/discover/fields';
import {omit} from 'sentry/utils/object/omit';
import type {IngestionMeta} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useReleaseStats} from 'sentry/utils/useReleaseStats';
import {useWidgetErrorCallback} from 'sentry/views/dashboards/contexts/widgetErrorContext';
import {
  WidgetType,
  type DashboardFilters,
  type Widget as TWidget,
  type WidgetQuery,
} from 'sentry/views/dashboards/types';
import {applyDashboardFilters, usesTimeSeriesData} from 'sentry/views/dashboards/utils';
import {
  findLinkedDashboardForField,
  getLinkedDashboardUrl,
} from 'sentry/views/dashboards/utils/getLinkedDashboardUrl';
import {getChartType} from 'sentry/views/dashboards/utils/getWidgetExploreUrl';
import type {WidgetTimeSeries} from 'sentry/views/dashboards/utils/transformTimeSeriesResponse';
import {withGlobalFilterFallback} from 'sentry/views/dashboards/utils/withGlobalFilterFallback';
import {WidgetLegendNameEncoderDecoder} from 'sentry/views/dashboards/widgetLegendNameEncoderDecoder';
import type {
  LegendSelection,
  TimeSeries,
} from 'sentry/views/dashboards/widgets/common/types';
import {plottablesCanBeVisualized} from 'sentry/views/dashboards/widgets/plottablesCanBeVisualized';
import {formatBreakdownLegendValue} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatBreakdownLegendValue';
import {formatTimeSeriesLabel} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesLabel';
import {formatTimeSeriesLabelForWidgetQuery} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesLabelForWidgetQuery';
import {createPlottableFromTimeSeriesAndWidget} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/createPlottableFromTimeSeries';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {Thresholds} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/thresholds';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {
  ExtrapolationConfidenceFooter,
  shouldShowExtrapolationConfidenceFooter,
} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';
import {useIncompleteBucketTooltipDetails} from 'sentry/views/explore/components/chart/incompleteBucketTooltip';
import {useHasExtrapolationConfidenceFooter} from 'sentry/views/explore/components/chart/useHasExtrapolationConfidenceFooter';
import {getExploreUrl} from 'sentry/views/explore/utils';
import {navigationTypeSuppressesThresholds} from 'sentry/views/insights/browser/webVitals/navigationType/utils';
import {TextAlignRight} from 'sentry/views/insights/common/components/textAlign';
import type {LoadableChartWidgetProps} from 'sentry/views/insights/common/components/widgets/types';
import {ModelName} from 'sentry/views/insights/pages/agents/components/modelName';
import {NegativeCostInfo} from 'sentry/views/insights/pages/agents/components/negativeCostWarning';
import {
  SeriesColorIndicator,
  WidgetFooterTable,
} from 'sentry/views/insights/pages/platform/shared/styles';
import {SpanFields} from 'sentry/views/insights/types';

import {canScaleThresholds} from './canScaleThresholds';
import {WidgetCardConfidenceFooter} from './confidenceFooter';
import {matchTimeSeriesToTableRowValue} from './matchTimeSeriesToTableRowValue';
import {scaleThresholdsToInterval} from './scaleThresholdsToInterval';
import {WidgetCardDataLoader} from './widgetCardDataLoader';

interface VisualizationWidgetProps {
  selection: PageFilters;
  widget: TWidget;
  annotationCounts?: AnnotationCount[];
  dashboardFilters?: DashboardFilters;
  droppedData?: DroppedDataProps;
  droppedDataFilterNote?: DroppedDataFilterNoteProps;
  isAnnotationsLoading?: boolean;
  isDroppedDataLoading?: boolean;
  isFullScreen?: boolean;
  layerControl?: ChartLayersControlProps;
  legendSelection?: LegendSelection;
  onAnnotationClick?: AnnotationClickHandler;
  onDataFetchStart?: () => void;
  onDataFetched?: (results: {
    breakdownTotal?: number | null;
    pageLinks?: string;
    tableResults?: any[];
    timeseriesResults?: WidgetTimeSeries[];
  }) => void;
  onLegendSelectionChange?: (selection: LegendSelection) => void;
  onZoom?: EChartDataZoomHandler;
  pinnedAnnotations?: AnnotationItem[];
  showConfidence?: boolean;
  showConfidenceWarning?: boolean;
  showLegend?: 'auto' | 'never' | 'always';
  showReleases?: boolean;
  tableItemLimit?: number;
  widgetInterval?: string;
}

function VisualizationWidgetComponent({
  widget,
  selection,
  dashboardFilters,
  onDataFetched,
  onDataFetchStart,
  tableItemLimit,
  widgetInterval,
  showConfidenceWarning,
  showLegend,
  onZoom,
  legendSelection,
  onLegendSelectionChange,
  isFullScreen,
  droppedData,
  droppedDataFilterNote,
  isAnnotationsLoading,
  isDroppedDataLoading,
  annotationCounts,
  pinnedAnnotations,
  onAnnotationClick,
  layerControl,
  showConfidence,
  showReleases = true,
}: VisualizationWidgetProps) {
  const onWidgetError = useWidgetErrorCallback();

  // WidgetLegendSelectionState persists legend selection to the URL with
  // keys in `seriesName|~|widgetId` format so each widget's selection is
  // tracked independently. TimeSeriesWidgetVisualization uses plain
  // series names. Decode on the way in and encode on the way out.
  const decodedLegendSelection = legendSelection
    ? decodeLegendSelection(legendSelection)
    : undefined;

  const handleLegendSelectionChange = onLegendSelectionChange
    ? (plain: LegendSelection) => {
        onLegendSelectionChange(encodeLegendSelection(plain, widget.id));
      }
    : undefined;

  const {releases: releasesWithDate} = useReleaseStats(selection, {
    enabled: showReleases,
  });

  const releases =
    releasesWithDate?.map(({date, version}) => ({timestamp: date, version})) ?? [];

  return (
    <WidgetCardDataLoader
      widget={widget}
      selection={selection}
      dashboardFilters={dashboardFilters}
      onDataFetched={onDataFetched}
      onDataFetchStart={onDataFetchStart}
      tableItemLimit={tableItemLimit}
      widgetInterval={widgetInterval}
    >
      {({
        timeseriesResults,
        timeseriesInterval,
        tableResults,
        errorMessage,
        loading,
        confidence,
        dataScanned,
        isSampled,
        sampleCount,
        ingestion,
      }) => {
        if (errorMessage && onWidgetError) {
          onWidgetError(widget, errorMessage);
        }

        return (
          <VisualizationWidgetContent
            widget={widget}
            timeseriesResults={timeseriesResults ?? []}
            tableResults={tableResults}
            errorMessage={errorMessage}
            loading={loading}
            releases={releases}
            showReleaseAs={showReleases ? 'bubble' : 'none'}
            dashboardFilters={dashboardFilters}
            showConfidence={showConfidence}
            showConfidenceWarning={showConfidenceWarning}
            showLegend={showLegend}
            confidence={confidence}
            dataScanned={dataScanned}
            isSampled={isSampled}
            sampleCount={sampleCount}
            ingestion={ingestion}
            onZoom={onZoom}
            legendSelection={decodedLegendSelection}
            onLegendSelectionChange={handleLegendSelectionChange}
            isFullScreen={isFullScreen}
            droppedData={droppedData}
            droppedDataFilterNote={droppedDataFilterNote}
            isAnnotationsLoading={isAnnotationsLoading}
            isDroppedDataLoading={isDroppedDataLoading}
            annotationCounts={annotationCounts}
            pinnedAnnotations={pinnedAnnotations}
            onAnnotationClick={onAnnotationClick}
            layerControl={layerControl}
            widgetInterval={timeseriesInterval ?? widgetInterval}
          />
        );
      }}
    </WidgetCardDataLoader>
  );
}

function shouldMemoizeVisualizationWidget(
  prevProps: VisualizationWidgetProps,
  props: VisualizationWidgetProps
) {
  // Title and description are rendered by the surrounding frame, so editing them
  // (e.g. typing a name in the widget builder) shouldn't re-run the series
  // transforms and redraw the chart
  return isEqual(
    {...prevProps, widget: omit(prevProps.widget, ['title', 'description'])},
    {...props, widget: omit(props.widget, ['title', 'description'])}
  );
}

export const VisualizationWidget = memo(
  VisualizationWidgetComponent,
  shouldMemoizeVisualizationWidget
);

interface VisualizationWidgetContentProps {
  loading: boolean;
  releases: Array<{timestamp: string; version: string}>;
  showReleaseAs: LoadableChartWidgetProps['showReleaseAs'];
  timeseriesResults: WidgetTimeSeries[];
  widget: TWidget;
  annotationCounts?: AnnotationCount[];
  confidence?: Confidence;
  dashboardFilters?: DashboardFilters;
  dataScanned?: 'full' | 'partial';
  droppedData?: DroppedDataProps;
  droppedDataFilterNote?: DroppedDataFilterNoteProps;
  errorMessage?: string;
  ingestion?: IngestionMeta;
  isAnnotationsLoading?: boolean;
  isDroppedDataLoading?: boolean;
  isFullScreen?: boolean;
  isSampled?: boolean | null;
  layerControl?: ChartLayersControlProps;
  legendSelection?: LegendSelection;
  onAnnotationClick?: AnnotationClickHandler;
  onLegendSelectionChange?: (selection: LegendSelection) => void;
  onZoom?: EChartDataZoomHandler;
  pinnedAnnotations?: AnnotationItem[];
  sampleCount?: number;
  showConfidence?: boolean;
  showConfidenceWarning?: boolean;
  showLegend?: 'auto' | 'never' | 'always';
  tableResults?: TableDataWithTitle[];
  widgetInterval?: string;
}

function VisualizationWidgetContent({
  widget,
  timeseriesResults,
  tableResults,
  errorMessage,
  loading,
  releases,
  showReleaseAs,
  dashboardFilters,
  showConfidence,
  showConfidenceWarning,
  showLegend,
  confidence,
  dataScanned,
  isSampled,
  sampleCount,
  ingestion,
  onZoom,
  legendSelection,
  onLegendSelectionChange,
  isFullScreen,
  droppedData,
  droppedDataFilterNote,
  isAnnotationsLoading,
  isDroppedDataLoading,
  annotationCounts,
  pinnedAnnotations,
  onAnnotationClick,
  layerControl,
  widgetInterval,
}: VisualizationWidgetContentProps) {
  const theme = useResolvedTheme();
  const organization = useOrganization();
  const hasExtrapolationConfidenceFooter = useHasExtrapolationConfidenceFooter();
  const {search} = useLocation();
  const locationQuery = useMemo(() => qs.parse(search), [search]);
  const {selection} = usePageFilters();

  const timeSeriesWithPlottable = timeseriesResults
    .map(({timeSeries, seriesName, queryIndex}) => {
      const widgetQuery = widget.queries[queryIndex];
      if (!widgetQuery) {
        return null;
      }

      const label = formatTimeSeriesLabelForWidgetQuery(timeSeries, widget, widgetQuery);
      const plottable = createPlottableFromTimeSeriesAndWidget(
        timeSeries,
        widget,
        label,
        seriesName,
        timeSeries.meta.isOther ? theme.tokens.dataviz.semantic.neutral : undefined
      );
      if (!plottable) {
        return null;
      }

      // Match the timeseries to its corresponding table result by query index
      const tableData = tableResults?.[queryIndex]?.data;

      return [timeSeries, plottable, tableData, widgetQuery] satisfies [
        TimeSeries,
        Plottable,
        TableDataWithTitle['data'] | undefined,
        WidgetQuery,
      ];
    })
    .filter(defined);

  const renderTooltipSeriesDetails = useIncompleteBucketTooltipDetails(
    timeSeriesWithPlottable.map(([timeSeries]) => timeSeries),
    ingestion?.completeThrough
  );

  const plottableWithNeedsColor = timeSeriesWithPlottable.filter(
    ([_, plottable]) => plottable.needsColor
  ).length;

  const colorPalette =
    plottableWithNeedsColor > 0
      ? theme.chart.getColorPalette(plottableWithNeedsColor - 1)
      : [];

  const showBreakdownData =
    !isFullScreen &&
    widget.legendType === 'breakdown' &&
    usesTimeSeriesData(widget.displayType) &&
    tableResults &&
    tableResults.length > 0;

  const breakdownSort = showBreakdownData ? getBreakdownSort(widget) : null;

  const footerTable = showBreakdownData ? (
    <WidgetFooterTable>
      {timeSeriesWithPlottable.map((series, index) => {
        const [timeSeries, plottable, tableDataRows, widgetQuery] = series;
        if (timeSeries.meta.isOther) {
          return null;
        }

        // Linked dashboards and custom labels use the query's first grouping column.
        const firstColumn = widgetQuery.columns[0];
        const linkedDashboard = findLinkedDashboardForField(widgetQuery, firstColumn);
        const yAxis = timeSeries.yAxis;
        const firstColumnGroupByValue = timeSeries.groupBy?.find(
          groupBy => groupBy.key === firstColumn
        )?.value;

        const value = tableDataRows
          ? matchTimeSeriesToTableRowValue({tableDataRows, timeSeries})
          : null;
        const dataType = timeSeries.meta.valueType;
        const dataUnit = timeSeries.meta.valueUnit ?? undefined;
        const label = plottable?.label ?? timeSeries.yAxis;

        const labelDisplay = renderBreakdownLabel(timeSeries, firstColumn, label);

        let labelContent = <Text>{labelDisplay}</Text>;

        if (
          organization.features.includes('visibility-explore-view') &&
          ((firstColumn &&
            (firstColumnGroupByValue === null ||
              typeof firstColumnGroupByValue === 'string')) ||
            (!firstColumn && widgetQuery.seriesLabel === 'query')) &&
          (widget.queries.length === 1 || widgetQuery.seriesLabel) &&
          widget.widgetType === WidgetType.SPANS
        ) {
          const exploreQuery = new MutableSearch(widgetQuery.conditions);
          for (const {key, value: groupByValue} of timeSeries.groupBy ?? []) {
            if (groupByValue === null) {
              exploreQuery.addFilterValue('!has', key);
            } else if (Array.isArray(groupByValue)) {
              exploreQuery.addFilterValues(key, groupByValue.map(String));
            } else {
              exploreQuery.addFilterValue(key, String(groupByValue));
            }
          }
          const exploreUrl = getExploreUrl({
            organization,
            selection,
            aggregateField: [
              {chartType: getChartType(widget.displayType), yAxes: [yAxis]},
            ],
            query: applyDashboardFilters({
              baseQuery: exploreQuery.formatString(),
              dashboardFilters: withGlobalFilterFallback(
                dashboardFilters,
                widgetQuery.globalFilterFallback
              ),
              widgetType: widget.widgetType,
            }),
          });
          labelContent = <Link to={exploreUrl}>{labelDisplay}</Link>;
        }

        if (
          linkedDashboard &&
          firstColumn &&
          widget.widgetType &&
          typeof firstColumnGroupByValue === 'string'
        ) {
          const linkedDashboardUrl = getLinkedDashboardUrl({
            linkedDashboard,
            organizationSlug: organization.slug,
            field: firstColumn,
            value: firstColumnGroupByValue,
            widgetType: widget.widgetType,
            dashboardFilters,
            locationQuery,
          });
          if (linkedDashboardUrl) {
            labelContent = <Link to={linkedDashboardUrl}>{labelDisplay}</Link>;
          }
        }

        return (
          <Fragment key={plottable.name}>
            <Container>
              <SeriesColorIndicator style={{backgroundColor: colorPalette[index]}} />
            </Container>
            <Tooltip title={label} showOnlyOnOverflow>
              {labelContent}
            </Tooltip>
            <TextAlignRight>
              {dataType === 'currency' && value !== null && value < 0 ? (
                <NegativeCostInfo cost={value} />
              ) : (
                formatBreakdownLegendValue(value, dataType, dataUnit)
              )}
            </TextAlignRight>
          </Fragment>
        );
      })}
    </WidgetFooterTable>
  ) : null;

  if (loading || (isDroppedDataLoading && !errorMessage)) {
    return <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  }

  if (errorMessage) {
    return <Widget.WidgetError error={errorMessage} />;
  }

  const timeseriesContainerPadding: ContainerProps = {
    paddingLeft: 'xl',
    paddingRight: 'xl',
    paddingBottom: 'lg',
  };

  const plottables: Plottable[] = timeSeriesWithPlottable.map(
    ([, plottable]) => plottable
  );

  if (
    !navigationTypeSuppressesThresholds(dashboardFilters, organization) &&
    (defined(widget.thresholds?.max_values?.max1) ||
      defined(widget.thresholds?.max_values?.max2))
  ) {
    plottables.push(
      new Thresholds({
        thresholds: canScaleThresholds(widget)
          ? scaleThresholdsToInterval(widget.thresholds, widgetInterval)
          : widget.thresholds,
        dataType: timeSeriesWithPlottable[0]?.[0]?.meta?.valueType,
      })
    );
  }

  // Check for empty plottables before rendering the visualization
  // This prevents TimeSeriesWidgetVisualization from throwing an error
  // that would get caught by ErrorBoundary and persist across filter changes
  const hasNoPlottableData = !plottablesCanBeVisualized(plottables);

  if (hasNoPlottableData) {
    return <TimeSeriesWidgetVisualization.NoData />;
  }

  let confidenceFooter: React.ReactNode = null;
  if (showConfidenceWarning && hasExtrapolationConfidenceFooter) {
    confidenceFooter =
      loading || !shouldShowExtrapolationConfidenceFooter(plottables) ? null : (
        <ExtrapolationConfidenceFooter plottables={plottables} />
      );
  } else if (showConfidenceWarning) {
    confidenceFooter = (
      <WidgetCardConfidenceFooter
        confidence={confidence}
        dataScanned={dataScanned}
        isSampled={isSampled}
        loading={loading}
        sampleCount={sampleCount}
        series={timeseriesResults.map(({timeSeries}) => timeSeries)}
        timeseriesResults={timeseriesResults}
        widget={widget}
        yAxis={widget.queries[0]?.aggregates[0] ?? ''}
      />
    );
  }

  const legendActions = layerControl ? (
    <ChartLayersControl triggerLabel="title" {...layerControl} />
  ) : undefined;

  const footer = (
    <Container {...timeseriesContainerPadding}>
      <Flex align="center" gap="sm">
        {confidenceFooter}
        {droppedDataFilterNote ? (
          <DroppedDataFilterNote {...droppedDataFilterNote} showIcon={false} />
        ) : null}
      </Flex>
    </Container>
  );

  if (showBreakdownData) {
    return (
      <Stack height="100%">
        <Container overflow="hidden" flex={2} {...timeseriesContainerPadding}>
          <TimeSeriesWidgetVisualization
            plottables={plottables}
            releases={releases}
            showReleaseAs={showReleaseAs}
            showLegend="never"
            axisRange={widget.axisRange}
            onZoom={onZoom}
            legendSelection={legendSelection}
            onLegendSelectionChange={onLegendSelectionChange}
            renderTooltipSeriesDetails={renderTooltipSeriesDetails}
            droppedData={droppedData}
            annotationCounts={annotationCounts}
            pinnedAnnotations={pinnedAnnotations}
            isAnnotationsLoading={isAnnotationsLoading}
            onAnnotationClick={onAnnotationClick}
            showConfidence={showConfidence}
            legendActions={legendActions}
          />
        </Container>
        {footer}
        <Stack flex={1} borderTopColor="primary" overflowY="auto">
          <Container flex={1} width="100%">
            {breakdownSort && (
              <Container padding="sm xl" borderBottomColor="primary">
                <InfoText
                  size="sm"
                  variant="muted"
                  title={t(
                    'Every series shows the same top groups, ranked by %s',
                    breakdownSort.field
                  )}
                >
                  {t('Sorted by %s', breakdownSort.field)}{' '}
                  <IconArrow
                    aria-label={
                      breakdownSort.kind === 'desc' ? t('High to low') : t('Low to high')
                    }
                    direction={breakdownSort.kind === 'desc' ? 'down' : 'up'}
                    size="xs"
                    variant="muted"
                  />
                </InfoText>
              </Container>
            )}
            {footerTable}
          </Container>
        </Stack>
      </Stack>
    );
  }

  return (
    <Stack height="100%">
      <Container flex={1} {...timeseriesContainerPadding}>
        <TimeSeriesWidgetVisualization
          plottables={plottables}
          releases={releases}
          showReleaseAs={showReleaseAs}
          showLegend={showLegend}
          axisRange={widget.axisRange}
          onZoom={onZoom}
          legendSelection={legendSelection}
          onLegendSelectionChange={onLegendSelectionChange}
          renderTooltipSeriesDetails={renderTooltipSeriesDetails}
          droppedData={droppedData}
          annotationCounts={annotationCounts}
          pinnedAnnotations={pinnedAnnotations}
          isAnnotationsLoading={isAnnotationsLoading}
          onAnnotationClick={onAnnotationClick}
          showConfidence={showConfidence}
          legendActions={legendActions}
        />
      </Container>
      {footer}
    </Stack>
  );
}

/**
 * Returns the sort that picks the top groups of a grouped time series widget,
 * when the breakdown legend should say what it is. The same top groups are
 * shown for every aggregate, so without it it looks like each aggregate has
 * its own ranking.
 */
function getBreakdownSort(widget: TWidget): {field: string; kind: 'asc' | 'desc'} | null {
  // Each query has its own sort, so one sort only describes a single query.
  const query = widget.queries[0];
  if (widget.queries.length !== 1 || !query?.orderby || query.columns.length === 0) {
    return null;
  }

  const field = query.orderby.replace(/^-+/, '');
  // A sort on the only plotted aggregate needs no explanation.
  if (
    !isAggregateField(field) ||
    query.aggregates.every(aggregate => aggregate === field)
  ) {
    return null;
  }

  return {field, kind: query.orderby.startsWith('-') ? 'desc' : 'asc'};
}

/**
 * Returns a custom label element for breakdown legend rows that need special rendering
 * (e.g., model icons for AI model fields), or falls back to the plain text label.
 * Any group by values other than the model are appended so rows stay distinguishable
 * when the widget groups by more than one column.
 */
function renderBreakdownLabel(
  timeSeries: TimeSeries,
  firstColumn?: string,
  fallbackLabel?: string
): React.ReactNode {
  const groupBy = timeSeries.groupBy ?? [];
  const modelGroupBy = groupBy.find(group => group.key === firstColumn);

  if (
    typeof modelGroupBy?.value !== 'string' ||
    (firstColumn !== SpanFields.GEN_AI_REQUEST_MODEL &&
      firstColumn !== SpanFields.GEN_AI_RESPONSE_MODEL)
  ) {
    return fallbackLabel;
  }

  const otherGroupBy = groupBy.filter(group => group !== modelGroupBy);
  const otherGroupByLabel =
    otherGroupBy.length > 0
      ? formatTimeSeriesLabel({...timeSeries, groupBy: otherGroupBy})
      : '';

  return (
    <Flex align="center">
      <ModelName modelId={modelGroupBy.value} size={14} />
      {otherGroupByLabel && <Text variant="inherit">{`,${otherGroupByLabel}`}</Text>}
    </Flex>
  );
}

/**
 * Decodes legend selection keys from `seriesName|~|widgetId` format to
 * plain `seriesName` keys used by `TimeSeriesWidgetVisualization`.
 */
function decodeLegendSelection(encoded: LegendSelection): LegendSelection {
  const decoded: LegendSelection = {};
  for (const key in encoded) {
    decoded[WidgetLegendNameEncoderDecoder.decodeSeriesNameForLegend(key, true)] =
      encoded[key]!;
  }
  // remove any keys that are empty strings
  const filteredSelections = Object.keys(decoded).reduce<LegendSelection>((acc, key) => {
    if (key && decoded[key] !== undefined) {
      acc[key] = decoded[key];
    }
    return acc;
  }, {});

  return filteredSelections;
}

/**
 * Encodes legend selection keys from plain `seriesName` format back to
 * `seriesName|~|widgetId` format used by `WidgetLegendSelectionState`.
 */
function encodeLegendSelection(
  plain: LegendSelection,
  widgetId: string | undefined
): LegendSelection {
  const encoded: LegendSelection = {};
  for (const key in plain) {
    encoded[WidgetLegendNameEncoderDecoder.encodeSeriesNameForLegend(key, widgetId)] =
      plain[key]!;
  }
  return encoded;
}
