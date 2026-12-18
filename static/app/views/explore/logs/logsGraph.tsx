import {Fragment, useMemo, useState} from 'react';
import {IconClock} from '@sentry/icons/clock';
import {IconContract} from '@sentry/icons/contract';
import {IconEllipsis} from '@sentry/icons/ellipsis';
import {IconExpand} from '@sentry/icons/expand';
import {IconGraph} from '@sentry/icons/graph';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Container, Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {ChartLayersControl} from 'sentry/components/charts/chartLayersControl';
import {useChartLayers} from 'sentry/components/charts/useChartLayers';
import {DroppedDataFilterNote} from 'sentry/components/droppedData/droppedDataFilterNote';
import {DroppedDataLLMContext} from 'sentry/components/droppedData/droppedDataLLMContext';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {NewQuery} from 'sentry/types/organization';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {EventView} from 'sentry/utils/discover/eventView';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {determineSeriesSampleCountAndIsSampled} from 'sentry/utils/timeSeries/determineSeriesSampleCount';
import {getTimeSeriesForQuery} from 'sentry/utils/timeSeries/getTimeSeriesForQuery';
import {useChartInterval} from 'sentry/utils/useChartInterval';
import {useIsShortViewport} from 'sentry/utils/useIsShortViewport';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {
  DashboardWidgetSource,
  DEFAULT_WIDGET_NAME,
  WidgetType,
} from 'sentry/views/dashboards/types';
import type {LegendSelection} from 'sentry/views/dashboards/widgets/common/types';
import {plottablesCanBeVisualized} from 'sentry/views/dashboards/widgets/plottablesCanBeVisualized';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {handleAddQueryToDashboard} from 'sentry/views/discover/utils';
import {useAlwaysMatchesCaseDetails} from 'sentry/views/explore/caseInsensitivityDefault';
import {
  ChartVisualization,
  useChartVisualizationPlottables,
} from 'sentry/views/explore/components/chart/chartVisualization';
import {ExtrapolationConfidenceFooter} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';
import {
  LowConfidenceTimeSeriesBadge,
  useShowLowConfidenceTimeSeriesBadge,
} from 'sentry/views/explore/components/chart/lowConfidenceTimeSeriesBadge';
import {SamplingWarning} from 'sentry/views/explore/components/chart/samplingWarning';
import type {ChartInfo} from 'sentry/views/explore/components/chart/types';
import {useHasExtrapolationConfidenceFooter} from 'sentry/views/explore/components/chart/useHasExtrapolationConfidenceFooter';
import {
  AddTransformationButton,
  VisualizeTransformationRows,
} from 'sentry/views/explore/components/toolbar/toolbarVisualize/visualizeTransformations';
import {useLogsPageDataQueryResult} from 'sentry/views/explore/contexts/logs/logsPageData';
import {formatSort} from 'sentry/views/explore/contexts/pageParamsContext/sortBys';
import {CHART_TYPE_TO_DISPLAY_TYPE} from 'sentry/views/explore/hooks/useAddToDashboard';
import {
  useQueryParamsAggregateFields,
  useQueryParamsAggregateSortBys,
  useQueryParamsGroupBys,
  useQueryParamsHasTransformations,
  useQueryParamsMode,
  useQueryParamsQuery,
  useQueryParamsSearch,
  useQueryParamsTopEventsLimit,
  useQueryParamsVisualizes,
  useSetQueryParamsVisualizes,
} from 'sentry/views/explore/queryParams/context';
import {isGroupBy} from 'sentry/views/explore/queryParams/groupBy';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {isVisualize, type Visualize} from 'sentry/views/explore/queryParams/visualize';
import {EXPLORE_CHART_TYPE_OPTIONS} from 'sentry/views/explore/spans/charts';
import type {RawCounts} from 'sentry/views/explore/useRawCounts';
import {
  combineConfidenceForSeries,
  getSamplingWarningReason,
  prettifyAggregation,
} from 'sentry/views/explore/utils';
import {
  getConditionalFilterInvalidSeriesMessageForYAxis,
  isConditionalAggregateYAxisValid,
} from 'sentry/views/explore/utils/conditionalAggregate';
import {isFormulaAggregate} from 'sentry/views/explore/utils/formulaAggregate';
import {getSaveAsAlertMenuItem} from 'sentry/views/explore/utils/saveAsAlertMenuItem';
import {visualizesToWidgetTransformations} from 'sentry/views/explore/utils/visualizesToWidgetTransformations';
import {ChartType} from 'sentry/views/insights/common/components/chart';
import type {SortedTimeSeries} from 'sentry/views/insights/common/queries/useSortedTimeSeries';
import {getAlertsUrl} from 'sentry/views/insights/common/utils/getAlertsUrl';

import {ConfidenceFooter} from './confidenceFooter';

interface LogsGraphProps {
  rawLogCounts: RawCounts;
  timeseriesResult: SortedTimeSeries;
}

export function LogsGraph({rawLogCounts, timeseriesResult}: LogsGraphProps) {
  const visualizes = useQueryParamsVisualizes();
  const setVisualizes = useSetQueryParamsVisualizes();

  function handleChartTypeChange(index: number, chartType: ChartType) {
    const newVisualizes = visualizes.map((visualize, i) => {
      if (i === index) {
        visualize = visualize.replace({chartType});
      }
      return visualize.serialize();
    });
    setVisualizes(newVisualizes);
  }

  function handleChartVisibilityChange(index: number, visible: boolean) {
    const newVisualizes = visualizes.map((visualize, i) => {
      if (i === index) {
        visualize = visualize.replace({visible});
      }
      return visualize.serialize();
    });
    setVisualizes(newVisualizes);
  }

  function handleTransformationsChange(
    index: number,
    transformations: readonly string[]
  ) {
    setVisualizes(
      visualizes.map((visualize, i) =>
        (i === index ? visualize.replace({transformations}) : visualize).serialize()
      )
    );
  }

  return (
    <Fragment>
      <DroppedDataLLMContext dataset={DiscoverDatasets.OURLOGS} />
      {visualizes.map((visualize, index) => {
        return (
          <Graph
            key={index}
            visualize={visualize}
            rawLogCounts={rawLogCounts}
            timeseriesResult={timeseriesResult}
            onChartTypeChange={chartType => handleChartTypeChange(index, chartType)}
            onChartVisibilityChange={visible =>
              handleChartVisibilityChange(index, visible)
            }
            onTransformationsChange={transformations =>
              handleTransformationsChange(index, transformations)
            }
          />
        );
      })}
    </Fragment>
  );
}

interface GraphProps extends LogsGraphProps {
  onChartTypeChange: (chartType: ChartType) => void;
  onChartVisibilityChange: (visible: boolean) => void;
  onTransformationsChange: (transformations: readonly string[]) => void;
  visualize: Visualize;
}

function Graph({
  onChartTypeChange,
  onChartVisibilityChange,
  onTransformationsChange,
  rawLogCounts,
  timeseriesResult,
  visualize,
}: GraphProps) {
  const showTransformationControls =
    visualize.visible && visualize.chartType !== ChartType.HEATMAP;
  const isShortViewport = useIsShortViewport();
  const {isEmpty: tableIsEmpty, isPending: tableIsPending} = useLogsPageDataQueryResult();

  const aggregate = visualize.yAxis;
  const userQuery = useQueryParamsQuery();
  const topEventsLimit = useQueryParamsTopEventsLimit();
  const {selection} = usePageFilters();
  const groupBys = useQueryParamsGroupBys();

  const [chartInterval, setChartInterval, intervalOptions] = useChartInterval();

  // Held here, not in the chart, because the chart remounts when its key
  // (chart type, date range, query, ...) changes and would lose the selection.
  const [legendSelection, setLegendSelection] = useState<LegendSelection>({});

  // Invalid `_if` filters skip the backend request; surface that as a chart error
  // instead of an empty/no-data state.
  const hasValidConditionalFilter = isConditionalAggregateYAxisValid(aggregate);

  const chartInfo: ChartInfo = useMemo(() => {
    // If the table is empty or pending, we want to withhold the chart data.
    // This is to avoid a state where there is data in the chart but not in
    // the table which is very weird. By withholding the chart data, we create
    // the illusion the 2 are being queries in sync.
    const withholdData = tableIsEmpty || tableIsPending;

    const series =
      withholdData || !hasValidConditionalFilter
        ? []
        : getTimeSeriesForQuery(
            timeseriesResult.data,
            aggregate,
            visualize.transformations
          );
    const isTopEvents = defined(topEventsLimit);
    const samplingMeta = determineSeriesSampleCountAndIsSampled(series, isTopEvents);
    const resultForChart = (
      hasValidConditionalFilter
        ? {...timeseriesResult, isPending: timeseriesResult.isPending || tableIsPending}
        : {
            ...timeseriesResult,
            error: new Error(getConditionalFilterInvalidSeriesMessageForYAxis(aggregate)),
            isError: true,
            isPending: false,
            isLoading: false,
            isFetching: false,
            isSuccess: false,
            status: 'error' as const,
          }
    ) as ChartInfo['timeseriesResult'];
    return {
      chartType: visualize.chartType,
      series,
      timeseriesResult: resultForChart,
      yAxis: aggregate,
      confidence: combineConfidenceForSeries(series),
      dataScanned: samplingMeta.dataScanned,
      isSampled: samplingMeta.isSampled,
      sampleCount: samplingMeta.sampleCount,
      samplingMode: undefined,
      topEvents: isTopEvents ? series.filter(s => !s.meta.isOther).length : undefined,
    };
  }, [
    aggregate,
    hasValidConditionalFilter,
    tableIsEmpty,
    tableIsPending,
    timeseriesResult,
    topEventsLimit,
    visualize,
  ]);

  const plottables = useChartVisualizationPlottables(chartInfo);
  const {
    droppedData,
    annotationCounts,
    pinnedAnnotations,
    isAnnotationsLoading,
    layerControl,
    onAnnotationClick,
    showConfidence,
  } = useChartLayers({
    dataset: DiscoverDatasets.OURLOGS,
    interval: chartInterval,
    plottables,
    source: 'explore',
    hidden: tableIsEmpty || tableIsPending,
  });
  const hasExtrapolationConfidenceFooter = useHasExtrapolationConfidenceFooter();
  const showLowConfidenceTimeSeriesBadge = useShowLowConfidenceTimeSeriesBadge({
    plottables,
    enabled: !tableIsEmpty && !tableIsPending,
  });

  const Title = (
    <Widget.WidgetTitle
      summary={
        !visualize.visible && plottablesCanBeVisualized(plottables) ? (
          <TimeSeriesWidgetVisualization
            plottables={plottables}
            showLegend="never"
            showXAxis="never"
            showYAxis="never"
          />
        ) : null
      }
      title={prettifyAggregation(aggregate) ?? aggregate}
    />
  );

  const samplingWarningReason = getSamplingWarningReason(
    aggregate,
    chartInfo.series,
    chartInfo.dataScanned
  );
  const TitleBadges =
    samplingWarningReason || showLowConfidenceTimeSeriesBadge ? (
      <Fragment>
        {samplingWarningReason ? (
          <SamplingWarning yAxis={aggregate} reason={samplingWarningReason} />
        ) : null}
        {showLowConfidenceTimeSeriesBadge ? <LowConfidenceTimeSeriesBadge /> : null}
      </Fragment>
    ) : null;

  const chartIcon =
    visualize.chartType === ChartType.LINE
      ? 'line'
      : visualize.chartType === ChartType.AREA
        ? 'area'
        : 'bar';

  const Actions = visualize.visible ? (
    <Fragment>
      {layerControl ? <ChartLayersControl {...layerControl} /> : null}
      <CompactSelect
        trigger={triggerProps => (
          <OverlayTrigger.Button
            {...triggerProps}
            tooltipProps={{
              title: t('Type of chart displayed in this visualization (ex. line)'),
            }}
            icon={<IconGraph type={chartIcon} />}
            variant="transparent"
            showChevron={false}
            size="xs"
          />
        )}
        value={visualize.chartType}
        menuTitle="Type"
        options={EXPLORE_CHART_TYPE_OPTIONS}
        onChange={option => onChartTypeChange(option.value)}
      />
      <CompactSelect
        value={chartInterval}
        onChange={({value}) => setChartInterval(value)}
        trigger={triggerProps => (
          <OverlayTrigger.Button
            {...triggerProps}
            tooltipProps={{
              title: t('Time interval displayed in this visualization (ex. 5m)'),
            }}
            icon={<IconClock />}
            variant="transparent"
            showChevron={false}
            size="xs"
          />
        )}
        menuTitle="Interval"
        options={intervalOptions}
      />
      <ContextMenu interval={chartInterval} visualize={visualize} />
      <Button
        aria-label={t('Collapse chart')}
        icon={<IconContract />}
        onClick={() => onChartVisibilityChange(false)}
        size="xs"
      />
    </Fragment>
  ) : (
    <Button
      aria-label={t('Expand chart')}
      icon={<IconExpand />}
      onClick={() => onChartVisibilityChange(true)}
      size="xs"
    />
  );

  const {period, start, end} = selection.datetime;
  const chartRemountKey = `${period}|${start}|${end}|${userQuery}|${aggregate}|${visualize.chartType}|${chartInterval}|${topEventsLimit}|${groupBys.join(',')}`;

  return (
    <Container minWidth="0" borderColor="primary" radius="md" background="primary">
      <Widget
        Title={Title}
        TitleBadges={TitleBadges}
        Actions={Actions}
        Visualization={
          visualize.visible && (
            <ChartVisualization
              key={chartRemountKey}
              legendSelection={legendSelection}
              onLegendSelectionChange={setLegendSelection}
              chartInfo={chartInfo}
              droppedData={droppedData.band}
              plottables={plottables}
              isDroppedDataLoading={droppedData.isLoading}
              annotationCounts={annotationCounts}
              pinnedAnnotations={pinnedAnnotations}
              isAnnotationsLoading={isAnnotationsLoading}
              onAnnotationClick={onAnnotationClick}
              showConfidence={showConfidence}
            />
          )
        }
        Footer={
          visualize.visible && (
            <Container containerType="inline-size">
              <Flex align="center" justify="between" gap="md">
                <Flex
                  flex="1"
                  minWidth="0"
                  direction={{zero: 'column', xl: 'row'}}
                  align={{zero: 'start', xl: 'center'}}
                  justify="between"
                  gap={{zero: 'xs', xl: 'md'}}
                >
                  {hasExtrapolationConfidenceFooter ? (
                    !chartInfo.timeseriesResult.isPending && (
                      <ExtrapolationConfidenceFooter plottables={plottables} />
                    )
                  ) : (
                    <ConfidenceFooter
                      chartInfo={chartInfo}
                      isLoading={chartInfo.timeseriesResult.isPending}
                      rawLogCounts={rawLogCounts}
                      hasUserQuery={!!userQuery}
                      disabled={
                        !hasValidConditionalFilter ||
                        (tableIsPending ? false : tableIsEmpty)
                      }
                    />
                  )}
                  {droppedData.filterNote ? (
                    <DroppedDataFilterNote
                      {...droppedData.filterNote}
                      hasUserQuery={!!userQuery}
                      showIcon={{zero: false, xl: true}}
                    />
                  ) : null}
                </Flex>
                {showTransformationControls ? (
                  <AddTransformationButton
                    traceItemDataset={TraceItemDataset.LOGS}
                    transformations={visualize.transformations}
                    onChange={onTransformationsChange}
                  />
                ) : null}
              </Flex>
            </Container>
          )
        }
        height={visualize.visible ? (isShortViewport ? 175 : 200) : 50}
        revealActions="always"
        borderless
      />
      {showTransformationControls && visualize.transformations.length > 0 ? (
        <Container padding="xl" paddingTop="0" paddingBottom="md">
          <VisualizeTransformationRows
            traceItemDataset={TraceItemDataset.LOGS}
            transformations={visualize.transformations}
            layout="inline"
            onChange={onTransformationsChange}
          />
        </Container>
      ) : null}
    </Container>
  );
}

function ContextMenu({interval, visualize}: {interval: string; visualize: Visualize}) {
  const location = useLocation();
  const organization = useOrganization();
  const hasTransformations = useQueryParamsHasTransformations();
  const {projects} = useProjects();
  const pageFilters = usePageFilters();

  const mode = useQueryParamsMode();
  const search = useQueryParamsSearch();
  const aggregateFields = useQueryParamsAggregateFields();
  const aggregateSortBys = useQueryParamsAggregateSortBys();
  const groupBys = useQueryParamsGroupBys();
  const {alert: alertCaseDetails, dashboard: dashboardCaseDetails} =
    useAlwaysMatchesCaseDetails({
      query: search.formatString(),
      yAxes: [visualize.yAxis],
      groupBys,
      mode,
    });

  const items = useMemo(() => {
    const project =
      projects.length === 1
        ? projects[0]
        : projects.find(p => p.id === `${pageFilters.selection.projects[0]}`);

    return [
      {
        ...getSaveAsAlertMenuItem({
          disabled: hasTransformations || isFormulaAggregate(visualize.yAxis),
          to: getAlertsUrl({
            project,
            query: search.formatString(),
            pageFilters: pageFilters.selection,
            aggregate: visualize.yAxis,
            organization,
            dataset: Dataset.EVENTS_ANALYTICS_PLATFORM,
            interval,
            eventTypes: [EventTypes.TRACE_ITEM_LOG],
          }),
          onAction: () => {
            trackAnalytics('logs.save_as', {
              save_type: 'alert',
              ui_source: 'chart',
              organization,
            });
            return;
          },
        }),
        details: alertCaseDetails,
      },
      {
        key: 'add-to-dashboard',
        textValue: t('Add to Dashboard'),
        details: dashboardCaseDetails,
        label: t('Add to Dashboard'),
        onAction: () => {
          trackAnalytics('logs.save_as', {
            save_type: 'dashboard',
            ui_source: 'chart',
            organization,
          });

          const fields =
            mode === Mode.SAMPLES
              ? []
              : aggregateFields
                  .map(aggregateField => {
                    if (isVisualize(aggregateField)) {
                      return aggregateField.yAxis;
                    }
                    if (isGroupBy(aggregateField)) {
                      return aggregateField.groupBy;
                    }
                    return null;
                  })
                  .filter(defined);

          const discoverQuery: NewQuery = {
            name: DEFAULT_WIDGET_NAME,
            fields,
            orderby: aggregateSortBys.map(formatSort),
            query: search.formatString(),
            version: 2,
            dataset: DiscoverDatasets.OURLOGS,
            yAxis: [visualize.yAxis],
          };

          const eventView = EventView.fromNewQueryWithPageFilters(
            discoverQuery,
            pageFilters.selection
          );
          eventView.display = CHART_TYPE_TO_DISPLAY_TYPE[visualize.chartType];

          handleAddQueryToDashboard({
            organization,
            location,
            eventView,
            yAxis: visualize.yAxis,
            widgetType: WidgetType.LOGS,
            source: DashboardWidgetSource.LOGS,
            transformations: visualizesToWidgetTransformations([visualize]),
          });
        },
      },
    ];
  }, [
    aggregateFields,
    aggregateSortBys,
    alertCaseDetails,
    dashboardCaseDetails,
    interval,
    location,
    mode,
    organization,
    pageFilters,
    projects,
    search,
    visualize,
    hasTransformations,
  ]);

  if (items.length === 0) {
    return null;
  }

  return (
    <DropdownMenu
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          size="xs"
          variant="transparent"
          icon={<IconEllipsis />}
          aria-label={t('Chart actions')}
        />
      )}
      position="bottom-end"
      items={items}
    />
  );
}
