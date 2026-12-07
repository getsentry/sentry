import {Fragment, memo, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {truncate} from '@sentry/core';
import * as Sentry from '@sentry/react';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import type {Location} from 'history';
import cloneDeep from 'lodash/cloneDeep';
import isEqual from 'lodash/isEqual';
import trimStart from 'lodash/trimStart';
import moment from 'moment-timezone';
import {parseAsInteger, parseAsString, useQueryStates} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Pagination} from '@sentry/scraps/pagination';
import {Select} from '@sentry/scraps/select';
import type {SelectValue} from '@sentry/scraps/select';
import type {Theme} from '@sentry/scraps/theme';
import {Tooltip} from '@sentry/scraps/tooltip';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {QuestionTooltip} from 'sentry/components/questionTooltip';
import {SearchBar} from 'sentry/components/searchBar';
import {ProvidedFormattedQuery} from 'sentry/components/searchQueryBuilder/formattedQuery';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {t, tct} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import type {User} from 'sentry/types/user';
import {CAN_MARK, trackAnalytics} from 'sentry/utils/analytics';
import {getUtcDateString} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {decodeColumnOrder} from 'sentry/utils/discover/decodeColumnOrder';
import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import type {EventView, MetaType} from 'sentry/utils/discover/eventView';
import type {RenderFunctionBaggage} from 'sentry/utils/discover/fieldRenderers';
import type {Sort} from 'sentry/utils/discover/fields';
import {
  getAggregateAlias,
  isAggregateField,
  isEquation,
  isEquationAlias,
  parseFunction,
  prettifyParsedFunction,
} from 'sentry/utils/discover/fields';
import {getPaginationProps} from 'sentry/utils/pagination';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {
  decodeInteger,
  decodeList,
  decodeScalar,
  decodeSorts,
} from 'sentry/utils/queryString';
import {useLocation} from 'sentry/utils/useLocation';
import type {ReactRouter3Navigate} from 'sentry/utils/useNavigate';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useProjects} from 'sentry/utils/useProjects';
import {useUser} from 'sentry/utils/useUser';
import {useUserTeams} from 'sentry/utils/useUserTeams';
import {getDatasetConfig} from 'sentry/views/dashboards/datasetConfig/base';
import {
  SavedDashboardQueryPriorityProvider,
  useDashboardQueryPriority,
} from 'sentry/views/dashboards/hooks/useDashboardQueryPriority';
import type {
  DashboardFilters,
  DashboardPermissions,
  DashboardQueryPriority,
  Widget,
} from 'sentry/views/dashboards/types';
import {
  DisplayType,
  PREBUILT_DASHBOARD_LABEL,
  WidgetType,
} from 'sentry/views/dashboards/types';
import {
  dashboardFiltersToString,
  eventViewFromWidget,
  getFieldsFromEquations,
  getWidgetDiscoverUrl,
  getWidgetIssueUrl,
  getWidgetReleasesUrl,
  isUsingPerformanceScore,
  performanceScoreTooltip,
  usesTimeSeriesData,
} from 'sentry/views/dashboards/utils';
import {checkUserHasEditAccess} from 'sentry/views/dashboards/utils/checkUserHasEditAccess';
import {
  getWidgetExploreUrl,
  getWidgetTableRowExploreUrlFunction,
} from 'sentry/views/dashboards/utils/getWidgetExploreUrl';
import {getWidgetMetricsUrl} from 'sentry/views/dashboards/utils/getWidgetMetricsUrl';
import {widgetCanUseTimeSeriesVisualization} from 'sentry/views/dashboards/utils/widgetCanUseTimeSeriesVisualization';
import {
  SESSION_DURATION_ALERT,
  WidgetDescription,
} from 'sentry/views/dashboards/widgetCard';
import type {
  GenericWidgetQueriesResult,
  OnDataFetchedProps,
} from 'sentry/views/dashboards/widgetCard/genericWidgetQueries';
import {IssueWidgetQueries} from 'sentry/views/dashboards/widgetCard/issueWidgetQueries';
import {ReleaseWidgetQueries} from 'sentry/views/dashboards/widgetCard/releaseWidgetQueries';
import {useWidgetChartLayers} from 'sentry/views/dashboards/widgetCard/useWidgetChartLayers';
import {VisualizationWidget} from 'sentry/views/dashboards/widgetCard/visualizationWidget';
import {WidgetCardChartContainer} from 'sentry/views/dashboards/widgetCard/widgetCardChartContainer';
import {WidgetQueries} from 'sentry/views/dashboards/widgetCard/widgetQueries';
import type {WidgetLegendSelectionState} from 'sentry/views/dashboards/widgetLegendSelectionState';
import {AgentsTracesTableWidgetVisualization} from 'sentry/views/dashboards/widgets/agentsTracesTableWidget/agentsTracesTableWidgetVisualization';
import {ALLOWED_CELL_ACTIONS} from 'sentry/views/dashboards/widgets/common/settings';
import {TableWidgetVisualization} from 'sentry/views/dashboards/widgets/tableWidget/tableWidgetVisualization';
import {
  convertTableDataToTabularData,
  decodeColumnAliases,
} from 'sentry/views/dashboards/widgets/tableWidget/utils';
import {Actions} from 'sentry/views/discover/table/cellAction';
import {TransactionLink} from 'sentry/views/discover/table/tableView';
import {getTargetForTransactionSummaryLink} from 'sentry/views/discover/utils';

import {
  getTableSearchColumns,
  getTableSearchConditions,
  WidgetViewerQueryField,
} from './widgetViewerModal/utils';

export interface DataWidgetViewerModalOptions {
  organization: Organization;
  widget: Widget;
  widgetLegendState: WidgetLegendSelectionState;
  dashboardCreator?: User;
  dashboardFilters?: DashboardFilters;
  dashboardPermissions?: DashboardPermissions;
  isPrebuiltDashboard?: boolean;
  onEdit?: () => void;
  queryPriority?: DashboardQueryPriority;
  widgetInterval?: string;
}

type Props = ModalRenderProps & DataWidgetViewerModalOptions;

const FULL_TABLE_ITEM_LIMIT = 20;
const HALF_TABLE_ITEM_LIMIT = 10;
const HALF_CONTAINER_HEIGHT = 300;
const BIG_NUMBER_HEIGHT = 160;

const TABLE_SEARCH_PARSERS = {
  [WidgetViewerQueryField.TABLE_SEARCH]: parseAsString.withDefault(''),
  [WidgetViewerQueryField.PAGE]: parseAsInteger,
  [WidgetViewerQueryField.CURSOR]: parseAsString,
};

const EMPTY_QUERY_NAME = '(Empty Query Condition)';

const shouldWidgetCardChartMemo = (prevProps: any, props: any) => {
  const selectionMatches = props.selection === prevProps.selection;
  const isNotTopNWidget =
    props.widget.displayType !== DisplayType.TOP_N && !defined(props.widget.limit);
  const legendMatches = isEqual(props.legendOptions, prevProps.legendOptions);
  return selectionMatches && isNotTopNWidget && legendMatches;
};

// WidgetCardChartContainer and WidgetCardChart rerenders if selection was changed.
// This is required because we want to prevent ECharts interactions from causing
// unnecessary rerenders which can break legends and zoom functionality.
const MemoizedWidgetCardChartContainer = memo(
  WidgetCardChartContainer,
  shouldWidgetCardChartMemo
);

type WidgetViewerTableProps = {
  caseInsensitive: boolean;
  cursor: string | undefined;
  dashboardFilters: DashboardFilters | undefined;
  modalSelection: PageFilters;
  onIssuesDataFetched: (results: OnDataFetchedProps) => void;
  renderIssuesTable: (result: GenericWidgetQueriesResult) => React.JSX.Element;
  renderTable: (result: GenericWidgetQueriesResult) => React.JSX.Element;
  tableWidget: Widget;
  widget: Widget;
  widgetInterval: string | undefined;
};

function WidgetViewerTable({
  caseInsensitive,
  cursor,
  dashboardFilters,
  modalSelection,
  onIssuesDataFetched,
  renderIssuesTable,
  renderTable,
  tableWidget,
  widget,
  widgetInterval,
}: WidgetViewerTableProps) {
  if (widget.displayType === DisplayType.AGENTS_TRACES_TABLE) {
    return (
      <AgentsTracesTableWidgetVisualization
        limit={FULL_TABLE_ITEM_LIMIT}
        tableWidths={widget.tableWidths}
      />
    );
  }

  const limit =
    widget.displayType === DisplayType.TABLE ||
    widget.displayType === DisplayType.CATEGORICAL_BAR
      ? FULL_TABLE_ITEM_LIMIT
      : HALF_TABLE_ITEM_LIMIT;

  switch (widget.widgetType) {
    case WidgetType.ISSUE:
      return (
        <IssueWidgetQueries
          widget={tableWidget}
          selection={modalSelection}
          limit={limit}
          cursor={cursor}
          dashboardFilters={dashboardFilters}
          widgetInterval={widgetInterval}
          onDataFetched={onIssuesDataFetched}
        >
          {renderIssuesTable}
        </IssueWidgetQueries>
      );
    case WidgetType.RELEASE:
      return (
        <ReleaseWidgetQueries
          widget={tableWidget}
          selection={modalSelection}
          limit={limit}
          cursor={cursor}
          dashboardFilters={dashboardFilters}
          widgetInterval={widgetInterval}
        >
          {renderTable}
        </ReleaseWidgetQueries>
      );
    default:
      return (
        <WidgetQueries
          widget={tableWidget}
          selection={modalSelection}
          limit={limit}
          cursor={cursor}
          caseInsensitive={caseInsensitive}
          dashboardFilters={dashboardFilters}
          widgetInterval={widgetInterval}
        >
          {({tableResults, loading, pageLinks}) =>
            renderTable({tableResults, loading, pageLinks})
          }
        </WidgetQueries>
      );
  }
}

interface QueryOption extends SelectValue<number> {
  getHighlightedQuery: (
    props: React.ComponentProps<typeof HighlightContainer>
  ) => React.ReactNode;
}

function QueryValue({option}: {option: QueryOption}) {
  return (
    option.getHighlightedQuery({display: 'block'}) ??
    (option.label || <EmptyQueryContainer>{EMPTY_QUERY_NAME}</EmptyQueryContainer>)
  );
}

function QueryOptionLabel({option}: {option: QueryOption}) {
  return (
    option.getHighlightedQuery({display: 'flex'}) ??
    (option.label || <EmptyQueryContainer>{EMPTY_QUERY_NAME}</EmptyQueryContainer>)
  );
}

function DataWidgetViewerModal(props: Props) {
  const {
    organization,
    widget,
    Footer,
    Body,
    Header,
    closeModal,
    onEdit,
    dashboardFilters,
    widgetLegendState,
    dashboardPermissions,
    dashboardCreator,
    isPrebuiltDashboard,
    queryPriority,
    widgetInterval,
  } = props;
  const {selection} = usePageFilters();
  const theme = useTheme();
  const location = useLocation();
  const {projects} = useProjects();
  const navigate = useNavigate();

  useEffect(() => {
    if (!CAN_MARK) {
      return;
    }
    try {
      const measure = performance.measure(
        'dashboard.widget.onFullScreenView',
        'dashboard.widget.fullScreenViewClick'
      );
      Sentry.metrics.distribution(
        'dashboards.widget.onFullScreenView',
        measure.duration,
        {unit: 'millisecond'}
      );
      performance.clearMarks('dashboard.widget.fullScreenViewClick');
      performance.clearMeasures('dashboard.widget.onFullScreenView');
    } catch {
      // performance.measure throws if the start mark doesn't exist (e.g. direct URL navigation)
    }
  }, []);

  // Opening the dropped-data drawer closes the fullscreen widget, since the
  // flyout can't layer over it. The route-based fullscreen is closed in
  // dashboards/detail; this covers the modal path (new/unsaved dashboards).
  useEffect(() => {
    if (defined(location.query.droppedData)) {
      closeModal();
    }
  }, [location.query.droppedData, closeModal]);
  // Get widget zoom from location
  // We use the start and end query params for just the initial state
  const start = decodeScalar(location.query[WidgetViewerQueryField.START]);
  const end = decodeScalar(location.query[WidgetViewerQueryField.END]);
  const isTableWidget = widget.displayType === DisplayType.TABLE;
  const hasSessionDuration = widget.queries.some(query =>
    query.aggregates.some(aggregate => aggregate.includes('session.duration'))
  );
  const locationPageFilter = useMemo(
    () =>
      start && end
        ? {...selection, datetime: {start, end, period: null, utc: null}}
        : selection,
    [start, end, selection]
  );

  const [modalSelection, setModalSelection] = useState(locationPageFilter);

  // Detect when a user clicks back and set the PageFilter state to match the location
  // We need to use useEffect to prevent infinite looping rerenders due to the setModalSelection call
  useEffect(() => {
    if (location.action === 'POP') {
      // oxlint-disable-next-line react/set-state-in-effect -- Synchronize modal state with browser back navigation.
      setModalSelection(locationPageFilter);
    }
  }, [location, locationPageFilter]);

  const [totalResults, setTotalResults] = useState<string | undefined>();

  // Get pagination settings from location
  const cursor = decodeScalar(location.query[WidgetViewerQueryField.CURSOR]);

  const [tableSearchQuery, setTableSearchQuery] = useQueryStates(TABLE_SEARCH_PARSERS, {
    history: 'replace',
    scroll: false,
  });
  const tableSearch = tableSearchQuery[WidgetViewerQueryField.TABLE_SEARCH];

  const writtenTableSearchRef = useRef(tableSearch);
  const [tableSearchBarKey, setTableSearchBarKey] = useState(0);
  const onTableSearchChange = useDebouncedCallback(
    (value: string) => {
      const search = value.trim();
      writtenTableSearchRef.current = search;
      void setTableSearchQuery({
        [WidgetViewerQueryField.TABLE_SEARCH]: search || null,
        // The matching rows start on a new first page
        [WidgetViewerQueryField.PAGE]: null,
        [WidgetViewerQueryField.CURSOR]: null,
      });
    },
    {wait: DEFAULT_DEBOUNCE_DURATION}
  );
  // The search bar is uncontrolled so a debounced URL write can't overwrite
  // newer keystrokes. Remount it when the URL changes on its own, such as on
  // browser back, so the input shows the search that filters the table.
  useEffect(() => {
    if (tableSearch !== writtenTableSearchRef.current) {
      writtenTableSearchRef.current = tableSearch;
      setTableSearchBarKey(key => key + 1);
    }
  }, [tableSearch]);

  // Get table column widths from location
  const widths = decodeList(location.query[WidgetViewerQueryField.WIDTH]);

  // Get table sort settings from location
  const sort = decodeScalar(location.query[WidgetViewerQueryField.SORT]);

  const sortedQueries = cloneDeep(
    sort ? widget.queries.map(query => ({...query, orderby: sort})) : widget.queries
  );

  // The table under the widget visualization can only show one query, but widgets might have multiple. Choose the query based on a URL parameter.
  // Note that the URL parameter might be incorrect or invalid, in which case we drop down to the first query
  let selectedQueryIndex =
    decodeInteger(location.query[WidgetViewerQueryField.QUERY]) ?? 0;

  if (defined(widget) && !defined(sortedQueries[selectedQueryIndex])) {
    selectedQueryIndex = 0;
  }

  const resolvedWidget =
    widget.displayType === DisplayType.TOP_N
      ? {...widget, displayType: DisplayType.AREA}
      : widget;

  // Widgets with limits rely on the sorting of the query
  // Set the orderby of the widget chart to match the location query params
  const primaryWidget = defined(resolvedWidget.limit)
    ? {...resolvedWidget, queries: sortedQueries}
    : resolvedWidget;

  const canUseTimeseriesVisualization =
    widgetCanUseTimeSeriesVisualization(primaryWidget);
  const chartLayers = useWidgetChartLayers({
    widget: primaryWidget,
    interval: widgetInterval,
    enabled: canUseTimeseriesVisualization,
  });
  const hasUserQuery =
    widget.queries.some(query => query.conditions) ||
    dashboardFiltersToString(dashboardFilters, widget.widgetType).trim() !== '';
  const {environments} = modalSelection;
  const droppedDataFilterNote =
    chartLayers.droppedData.filterNote && (hasUserQuery || environments.length > 0)
      ? {...chartLayers.droppedData.filterNote, environments, hasUserQuery}
      : undefined;

  // Create Table widget
  const tableWidget = {
    ...cloneDeep({...widget, queries: [sortedQueries[selectedQueryIndex]!]}),
    displayType: DisplayType.TABLE,
    // Strip `limit` for Table widgets to avoid stale values from previous display types
    // (e.g., a widget that was previously a chart with limit 3). The viewer's own
    // FULL_TABLE_ITEM_LIMIT / HALF_TABLE_ITEM_LIMIT will be used instead.
    limit: isTableWidget ? undefined : widget.limit,
  };

  const tableSearchColumns =
    widget.displayType === DisplayType.AGENTS_TRACES_TABLE
      ? []
      : getTableSearchColumns(
          sortedQueries[selectedQueryIndex]!.columns,
          widget.widgetType
        );
  const tableSearchConditions = getTableSearchConditions(tableSearchColumns, tableSearch);
  if (tableSearchConditions) {
    const tableQuery = tableWidget.queries[0]!;
    tableQuery.conditions = tableQuery.conditions
      ? `(${tableQuery.conditions}) ${tableSearchConditions}`
      : tableSearchConditions;
  }

  const {aggregates, columns} = tableWidget.queries[0]!;
  const {orderby} = widget.queries[0]!;
  const rawOrderby = trimStart(orderby, '-');

  const fields =
    widget.displayType === DisplayType.TABLE && defined(tableWidget.queries[0]!.fields)
      ? tableWidget.queries[0]!.fields
      : [...columns, ...aggregates];

  // Timeseries Widgets (Line, Area, Bar) allow the user to specify an orderby
  // that is not explicitly selected as an aggregate or column. We need to explicitly
  // include the orderby in the table widget aggregates and columns otherwise
  // eventsv2 will complain about sorting on an unselected field.
  if (
    widget.displayType !== DisplayType.TABLE &&
    orderby &&
    !isEquationAlias(rawOrderby) &&
    // Normalize to the aggregate alias because we may still have widgets
    // that store that format
    !fields.map(getAggregateAlias).includes(getAggregateAlias(rawOrderby))
  ) {
    fields.push(rawOrderby);
    if (isAggregateField(rawOrderby) || isEquation(rawOrderby)) {
      tableWidget.queries.forEach(query => {
        if (!query.aggregates.includes(rawOrderby)) {
          query.aggregates.push(rawOrderby);
        }
      });
    } else {
      tableWidget.queries.forEach(query => {
        if (!query.columns.includes(rawOrderby)) {
          query.columns.push(rawOrderby);
        }
      });
    }
  }

  // Default table columns for visualizations that don't have a group by set
  const hasGroupBy = (widget.queries[0]?.columns.length ?? 0) > 0;
  const shouldReplaceTableColumns =
    [
      DisplayType.AREA,
      DisplayType.LINE,
      DisplayType.BIG_NUMBER,
      DisplayType.BAR,
    ].includes(widget.displayType) &&
    widget.widgetType !== undefined &&
    [WidgetType.ERRORS, WidgetType.RELEASE].includes(widget.widgetType) &&
    !hasGroupBy;

  // Updates fields by adding any individual terms from equation fields as a column
  if (!isTableWidget) {
    const equationFields = getFieldsFromEquations(fields);
    equationFields.forEach(term => {
      if (isAggregateField(term) && !aggregates.includes(term)) {
        aggregates.unshift(term);
      }
      if (!isAggregateField(term) && !columns.includes(term)) {
        columns.unshift(term);
      }
    });
  }

  // Add any group by columns into table fields if missing
  columns.forEach(column => {
    if (!fields.includes(column)) {
      fields.unshift(column);
    }
  });

  if (shouldReplaceTableColumns) {
    if (widget.widgetType === WidgetType.ERRORS) {
      if (fields.length === 1) {
        tableWidget.queries[0]!.orderby =
          tableWidget.queries[0]!.orderby || `-${fields[0]}`;
      }
      fields.unshift('title');
      columns.unshift('title');
    } else {
      fields.unshift('release');
      columns.unshift('release');
    }
  }

  const eventView = eventViewFromWidget(
    tableWidget.title,
    tableWidget.queries[0]!,
    modalSelection
  );

  const queryOptions: QueryOption[] = sortedQueries.map((query, index) => {
    const {name, conditions} = query;
    // Creates the highlighted query elements to be used in the Query Select
    const dashboardFiltersString = dashboardFiltersToString(
      dashboardFilters,
      widget.widgetType
    );

    const getHighlightedQuery = (
      highlightedContainerProps: React.ComponentProps<typeof HighlightContainer>
    ) => {
      const queryString = `${conditions} ${dashboardFiltersString}`.trim();
      return !name && !!queryString ? (
        <HighlightContainer {...highlightedContainerProps}>
          <ProvidedFormattedQuery query={queryString} />
        </HighlightContainer>
      ) : null;
    };

    return {label: truncate(name || conditions, 120), value: index, getHighlightedQuery};
  });

  function onLegendSelectChanged({selected}: {selected: Record<string, boolean>}) {
    widgetLegendState.setWidgetSelectionState(selected, widget);
    trackAnalytics('dashboards_views.widget_viewer.toggle_legend', {
      organization,
      widget_type: widget.widgetType ?? WidgetType.ERRORS,
      display_type: widget.displayType,
    });
  }

  function renderTable({tableResults, loading, pageLinks}: GenericWidgetQueriesResult) {
    return (
      <ViewerTableV2
        tableResults={tableResults}
        loading={loading}
        pageLinks={pageLinks}
        fields={fields}
        widget={widget}
        tableWidget={tableWidget}
        dashboardFilters={dashboardFilters}
        modalSelection={modalSelection}
        widths={widths}
        location={location}
        organization={organization}
        navigate={navigate}
        eventView={eventView}
        theme={theme}
        projects={projects}
        selectedQueryIndex={selectedQueryIndex}
      />
    );
  }

  const onIssuesDataFetched = useCallback(({totalCount}: OnDataFetchedProps) => {
    // onDataFetched also fires without a count while the next page loads, so keep
    // showing the last known total until a new one arrives
    if (totalCount !== undefined) {
      setTotalResults(totalCount);
    }
  }, []);

  const renderIssuesTable = ({
    tableResults,
    loading,
    pageLinks,
  }: GenericWidgetQueriesResult) => {
    return (
      <ViewerTableV2
        tableResults={tableResults}
        loading={loading}
        pageLinks={pageLinks}
        fields={fields}
        widget={widget}
        tableWidget={tableWidget}
        dashboardFilters={dashboardFilters}
        modalSelection={modalSelection}
        widths={widths}
        location={location}
        organization={organization}
        navigate={navigate}
        eventView={eventView}
        theme={theme}
        projects={projects}
        selectedQueryIndex={selectedQueryIndex}
      />
    );
  };

  const onZoom = (_evt: any, chart: any) => {
    const model = chart.getModel();
    const {startValue, endValue} = model._payload.batch[0];
    const newStart = getUtcDateString(moment.utc(startValue));
    const newEnd = getUtcDateString(moment.utc(endValue));
    setModalSelection({
      ...modalSelection,
      datetime: {...modalSelection.datetime, start: newStart, end: newEnd, period: null},
    });
    navigate({
      pathname: location.pathname,
      query: {
        ...location.query,
        [WidgetViewerQueryField.START]: newStart,
        [WidgetViewerQueryField.END]: newEnd,
      },
    });
    trackAnalytics('dashboards_views.widget_viewer.zoom', {
      organization,
      widget_type: widget.widgetType ?? WidgetType.ERRORS,
      display_type: widget.displayType,
    });
  };

  const currentUser = useUser();
  const {teams: userTeams} = useUserTeams();
  const hasEditAccess =
    checkUserHasEditAccess(
      currentUser,
      userTeams,
      organization,
      dashboardPermissions,
      dashboardCreator
    ) && !isPrebuiltDashboard;

  const shouldRenderChartVisualization =
    widget.displayType !== DisplayType.TABLE &&
    widget.displayType !== DisplayType.AGENTS_TRACES_TABLE;

  const shouldRenderTable =
    // At the moment, issue tables do not support aggregates, so we should never render the table in full screen for timeseries widgets
    !(widget.widgetType === WidgetType.ISSUE && usesTimeSeriesData(widget.displayType)) &&
    widget.displayType !== DisplayType.RAGE_AND_DEAD_CLICKS &&
    widget.displayType !== DisplayType.SERVER_TREE;

  const widgetViewer = (
    <Fragment>
      {hasSessionDuration && SESSION_DURATION_ALERT}
      {shouldRenderChartVisualization && (
        <ChartContainer
          height={
            widget.displayType === DisplayType.BIG_NUMBER
              ? BIG_NUMBER_HEIGHT
              : HALF_CONTAINER_HEIGHT
          }
        >
          {canUseTimeseriesVisualization ? (
            <VisualizationWidget
              selection={modalSelection}
              dashboardFilters={dashboardFilters}
              widget={primaryWidget}
              tableItemLimit={widget.limit ?? undefined}
              onZoom={onZoom}
              isFullScreen
              showConfidenceWarning={
                widget.widgetType === WidgetType.SPANS ||
                widget.widgetType === WidgetType.TRACEMETRICS ||
                widget.widgetType === WidgetType.LOGS
              }
              widgetInterval={widgetInterval}
              showReleases={chartLayers.showReleases}
              showConfidence={chartLayers.showConfidence}
              droppedData={chartLayers.droppedData.band}
              droppedDataFilterNote={droppedDataFilterNote}
              isDroppedDataLoading={chartLayers.droppedData.isLoading}
              layerControl={chartLayers.layerControl}
            />
          ) : (
            <MemoizedWidgetCardChartContainer
              selection={modalSelection}
              dashboardFilters={dashboardFilters}
              // Top N charts rely on the orderby of the table
              widget={primaryWidget}
              tableItemLimit={widget.limit ?? undefined}
              onZoom={onZoom}
              onLegendSelectChanged={onLegendSelectChanged}
              legendOptions={{
                selected: widgetLegendState.getWidgetSelectionState(widget),
              }}
              noPadding
              widgetLegendState={widgetLegendState}
              showConfidenceWarning={
                widget.widgetType === WidgetType.SPANS ||
                widget.widgetType === WidgetType.TRACEMETRICS ||
                widget.widgetType === WidgetType.LOGS
              }
              widgetInterval={widgetInterval}
            />
          )}
        </ChartContainer>
      )}
      {widget.queries.length > 1 && (
        <Alert.Container>
          <Alert variant="info">
            {t(
              'This widget was built with multiple queries. Table data can only be displayed for one query at a time. To edit any of the queries, edit the widget.'
            )}
          </Alert>
        </Alert.Container>
      )}
      {(widget.queries.length > 1 || widget.queries[0]!.conditions) && (
        <Container marginBottom="xl" position="relative">
          <Select
            value={selectedQueryIndex}
            options={queryOptions}
            dropdownIndicator={widget.queries.length < 2 ? null : undefined}
            onChange={option => {
              navigate(
                {
                  pathname: location.pathname,
                  query: {
                    ...location.query,
                    [WidgetViewerQueryField.QUERY]: option.value,
                    [WidgetViewerQueryField.PAGE]: undefined,
                    [WidgetViewerQueryField.CURSOR]: undefined,
                  },
                },
                {replace: true}
              );

              trackAnalytics('dashboards_views.widget_viewer.select_query', {
                organization,
                widget_type: widget.widgetType ?? WidgetType.ERRORS,
                display_type: widget.displayType,
              });
            }}
            components={{Value: QueryValue, OptionLabel: QueryOptionLabel}}
            styles={{
              singleValue: base => ({
                ...base,
                wordBreak: 'break-word',
                padding: `0 ${theme.space.xs}`,
              }),
            }}
            searchable={false}
            disabled={widget.queries.length < 2}
          />
          {widget.queries.length === 1 && (
            <StyledQuestionTooltip
              title={t('To edit this query, you must edit the widget.')}
              size="sm"
            />
          )}
        </Container>
      )}
      {shouldRenderTable && tableSearchColumns.length > 0 && (
        <Container marginBottom="md">
          <SearchBar
            key={tableSearchBarKey}
            defaultQuery={tableSearch}
            onChange={onTableSearchChange}
            placeholder={t('Search %s', tableSearchColumns.join(', '))}
            aria-label={t('Search table')}
          />
        </Container>
      )}
      {shouldRenderTable && (
        <WidgetViewerTable
          // People type a search in lower case, so match it regardless of case
          caseInsensitive={tableSearchConditions !== ''}
          cursor={cursor}
          dashboardFilters={dashboardFilters}
          modalSelection={modalSelection}
          onIssuesDataFetched={onIssuesDataFetched}
          renderIssuesTable={renderIssuesTable}
          renderTable={renderTable}
          tableWidget={tableWidget}
          widget={widget}
          widgetInterval={widgetInterval}
        />
      )}
    </Fragment>
  );

  return (
    <SavedDashboardQueryPriorityProvider priority={queryPriority}>
      <Header closeButton>
        <Stack gap="md">
          <Flex align="center" gap="sm">
            <h3>{widget.title}</h3>
          </Flex>
          {widget.description && (
            <Tooltip
              title={widget.description}
              containerDisplayMode="grid"
              showOnlyOnOverflow
              position="bottom"
            >
              <WidgetDescription>{widget.description}</WidgetDescription>
            </Tooltip>
          )}
        </Stack>
      </Header>
      <Body>{widgetViewer}</Body>
      <Footer>
        <Flex align="center" justify="between" gap="md" flex="1">
          {renderTotalResults(totalResults, widget.widgetType)}
          <Grid flow="column" align="center" gap="md">
            {onEdit && widget.id && (
              <Button
                onClick={() => {
                  closeModal();
                  onEdit();
                  trackAnalytics('dashboards_views.widget_viewer.edit', {
                    organization,
                    widget_type: widget.widgetType ?? WidgetType.ERRORS,
                    display_type: widget.displayType,
                  });
                }}
                disabled={!hasEditAccess}
                tooltipProps={{
                  title: hasEditAccess
                    ? undefined
                    : isPrebuiltDashboard
                      ? tct('[label] dashboards cannot be edited', {
                          label: PREBUILT_DASHBOARD_LABEL,
                        })
                      : t('You do not have permission to edit this widget'),
                }}
              >
                {t('Edit Widget')}
              </Button>
            )}
            {widget.widgetType && (
              <OpenButton
                widget={primaryWidget}
                dashboardFilters={dashboardFilters}
                organization={organization}
                selection={modalSelection}
                selectedQueryIndex={selectedQueryIndex}
                disabled={isUsingPerformanceScore(widget)}
                disabledTooltip={
                  isUsingPerformanceScore(widget) ? performanceScoreTooltip : undefined
                }
              />
            )}
          </Grid>
        </Flex>
      </Footer>
    </SavedDashboardQueryPriorityProvider>
  );
}

interface OpenButtonProps {
  dashboardFilters: DashboardFilters | undefined;
  organization: Organization;
  selectedQueryIndex: number;
  selection: PageFilters;
  widget: Widget;
  disabled?: boolean;
  disabledTooltip?: string;
}

function OpenButton({
  widget,
  dashboardFilters,
  selection,
  organization,
  selectedQueryIndex,
  disabled,
  disabledTooltip,
}: OpenButtonProps) {
  const {priority: queryPriority} = useDashboardQueryPriority();
  let openLabel: string;
  let path: string;
  switch (widget.widgetType) {
    case WidgetType.ISSUE:
      openLabel = t('Open in Issues');
      path = getWidgetIssueUrl(widget, dashboardFilters, selection, organization);
      break;
    case WidgetType.RELEASE:
      openLabel = t('Open in Releases');
      path = getWidgetReleasesUrl(widget, dashboardFilters, selection, organization);
      break;
    case WidgetType.SPANS:
    case WidgetType.LOGS: {
      openLabel = t('Open in Explore');
      const multiQueryUnsupported = widget.queries.length > 1;
      if (multiQueryUnsupported) {
        return (
          <Tooltip
            title={t('Explore does not support multiple queries for this dataset')}
          >
            <Button variant="primary" disabled>
              {openLabel}
            </Button>
          </Tooltip>
        );
      }
      path = getWidgetExploreUrl(
        widget,
        dashboardFilters,
        selection,
        organization,
        undefined,
        undefined,
        queryPriority
      )!;
      break;
    }
    case WidgetType.TRACEMETRICS:
      openLabel = t('Open in Explore');
      path = getWidgetMetricsUrl(
        widget,
        dashboardFilters,
        selection,
        organization,
        queryPriority
      );
      break;
    case WidgetType.PREPROD_APP_SIZE:
      // Mobile app size widgets are not integrated with Explore or Discover
      return null;
    default:
      openLabel = t('Open in Explore');
      path = getWidgetDiscoverUrl(
        {...widget, queries: [widget.queries[selectedQueryIndex]!]},
        dashboardFilters,
        selection,
        organization
      );
      break;
  }

  return (
    <Tooltip title={disabledTooltip} disabled={!disabled}>
      <LinkButton
        to={path}
        variant="primary"
        disabled={disabled}
        onClick={() => {
          trackAnalytics('dashboards_views.widget_viewer.open_source', {
            organization,
            widget_type: widget.widgetType ?? WidgetType.ERRORS,
            display_type: widget.displayType,
          });
        }}
      >
        {openLabel}
      </LinkButton>
    </Tooltip>
  );
}

function renderTotalResults(totalResults?: string, widgetType?: WidgetType) {
  if (totalResults === undefined) {
    return <span />;
  }
  switch (widgetType) {
    case WidgetType.ISSUE:
      return (
        <span>
          {tct('[description:Total Issues:] [total]', {
            description: <strong />,
            total: totalResults === '1000' ? '1000+' : totalResults,
          })}
        </span>
      );
    default:
      return <span />;
  }
}

interface ViewerTableV2Props {
  dashboardFilters: DashboardFilters | undefined;
  eventView: EventView;
  fields: string[];
  loading: boolean;
  location: Location;
  modalSelection: PageFilters;
  navigate: ReactRouter3Navigate;
  organization: Organization;
  projects: Project[];
  selectedQueryIndex: number;
  tableWidget: Widget;
  theme: Theme;
  widget: Widget;
  widths: string[];
  pageLinks?: string;
  tableResults?: TableDataWithTitle[];
}

function ViewerTableV2({
  widget,
  tableResults,
  loading,
  pageLinks,
  fields,
  widths,
  tableWidget,
  location,
  organization,
  navigate,
  eventView,
  theme,
  projects,
  dashboardFilters,
  modalSelection,
  selectedQueryIndex,
}: ViewerTableV2Props) {
  const {priority: queryPriority} = useDashboardQueryPriority();
  const page = decodeInteger(location.query[WidgetViewerQueryField.PAGE]) ?? 0;
  const links = parseLinkHeader(pageLinks ?? null);

  function sortable(key: string) {
    if (tableWidget.widgetType === WidgetType.ISSUE) {
      return false;
    }
    if (tableWidget.widgetType === WidgetType.RELEASE) {
      return isAggregateField(key);
    }
    return true;
  }

  const columnOrder = decodeColumnOrder(
    fields.map(field => ({field})),
    tableResults?.[0]?.meta
  );

  const tableColumns = columnOrder.map((column, index) => ({
    key: column.key,
    type: column.type === 'never' ? null : column.type,
    sortable: sortable(column.key),
    width: widths[index] ? parseInt(widths[index], 10) || -1 : -1,
  }));
  const datasetConfig = getDatasetConfig(widget.widgetType);
  const aliases = decodeColumnAliases(
    tableColumns,
    tableWidget.queries[selectedQueryIndex]?.fieldAliases ?? [],
    datasetConfig?.getFieldHeaderMap?.(tableWidget.queries[selectedQueryIndex]) ?? {}
  );

  for (const column of tableColumns) {
    // Inject any prettified function names that aren't currently aliased into the aliases
    const parsedFunction = parseFunction(column.key);
    if (!aliases[column.key] && parsedFunction) {
      aliases[column.key] = prettifyParsedFunction(parsedFunction);
    }
  }

  if (loading) {
    return (
      <TableWidgetVisualization.LoadingPlaceholder
        columns={tableColumns}
        aliases={aliases}
      />
    );
  }

  const tableSort = decodeSorts(tableWidget.queries[0]?.orderby)[0];
  const data = convertTableDataToTabularData(tableResults?.[0]);

  function onChangeSort(newSort: Sort) {
    trackAnalytics('dashboards_views.widget_viewer.sort', {
      organization,
      widget_type: widget.widgetType ?? WidgetType.ERRORS,
      display_type: widget.displayType,
      column: newSort.field,
      order: newSort.kind,
    });

    navigate(
      {
        ...location,
        query: {
          ...location.query,
          sort: `${newSort.kind === 'desc' ? '-' : ''}${newSort.field}`,
        },
      },
      {replace: true, preventScrollReset: true}
    );
  }

  const cellActions =
    organization.features.includes('visibility-explore-view') &&
    tableWidget.widgetType === WidgetType.SPANS
      ? [...ALLOWED_CELL_ACTIONS, Actions.OPEN_ROW_IN_EXPLORE]
      : ALLOWED_CELL_ACTIONS;

  return (
    <Fragment>
      <TableWidgetVisualization
        tableData={data}
        columns={tableColumns}
        aliases={aliases}
        sort={tableSort}
        onChangeSort={onChangeSort}
        getRenderer={(field, dataRow, meta) => {
          // getCustomFieldRenderer should be defined for all datasets, and getFieldRenderer should be used as a fallback, hence the renderer is always defined
          const customRenderer = datasetConfig?.getCustomFieldRenderer?.(
            field,
            meta as MetaType,
            widget,
            organization,
            dashboardFilters,
            queryPriority
          )!;

          // For SPANS widgets, the customRenderer already returns a link, so we shouldn't wrap it
          // to avoid nested anchor tags
          if (
            field === 'transaction' &&
            dataRow.transaction &&
            widget.widgetType !== WidgetType.SPANS
          ) {
            return function (cellData, baggage) {
              return (
                <TransactionLink
                  data-test-id="widget-viewer-transaction-link"
                  to={getTargetForTransactionSummaryLink(
                    dataRow,
                    organization,
                    projects,
                    eventView
                  )}
                >
                  {customRenderer(cellData, baggage)}
                </TransactionLink>
              );
            };
          }

          return customRenderer;
        }}
        makeBaggage={(field, _dataRow, meta) => {
          const unit = meta.units?.[field] as string | undefined;

          return {
            location,
            navigate,
            organization,
            theme,
            unit,
            eventView,
          } satisfies RenderFunctionBaggage;
        }}
        allowedCellActions={cellActions}
        onTriggerCellAction={(action, _value, dataRow) => {
          if (action === Actions.OPEN_ROW_IN_EXPLORE) {
            const getExploreUrl = getWidgetTableRowExploreUrlFunction(
              modalSelection,
              widget,
              organization,
              dashboardFilters,
              selectedQueryIndex,
              queryPriority
            );
            const exploreUrl = getExploreUrl(dataRow);
            if (exploreUrl) {
              navigate(exploreUrl);
            }
          }
        }}
      />
      {!(
        tableWidget.queries[0]!.orderby.match(/^-?release$/) &&
        tableWidget.widgetType === WidgetType.RELEASE
      ) &&
        (links?.previous?.results || links?.next?.results) && (
          <Pagination
            {...getPaginationProps(pageLinks)}
            onCursor={(nextCursor, delta) => {
              let nextPage = isNaN(page) ? delta : page + delta;
              let newCursor = nextCursor;
              // unset cursor and page when we navigate back to the first page
              // also reset cursor if somehow the previous button is enabled on
              // first page and user attempts to go backwards
              if (nextPage <= 0) {
                newCursor = undefined;
                nextPage = 0;
              }
              navigate(
                {
                  pathname: location.pathname,
                  query: {
                    ...location.query,
                    [WidgetViewerQueryField.CURSOR]: newCursor,
                    [WidgetViewerQueryField.PAGE]: nextPage,
                  },
                },
                {replace: true, preventScrollReset: true}
              );

              trackAnalytics('dashboards_views.widget_viewer.paginate', {
                organization,
                widget_type: widget.widgetType ?? WidgetType.ERRORS,
                display_type: widget.displayType,
              });
            }}
          />
        )}
    </Fragment>
  );
}

export const modalCss = css`
  width: 100%;
  max-width: 1200px;
`;

const ChartContainer = styled('div')<{height?: number | null}>`
  display: flex;
  flex-direction: column;
  height: ${p => (p.height ? `${p.height}px` : 'auto')};
  position: relative;
  padding-bottom: ${p => p.theme.space['2xl']};
`;

const StyledQuestionTooltip = styled(QuestionTooltip)`
  position: absolute;
  top: ${p => p.theme.space.lg};
  right: ${p => p.theme.space.xl};
`;

const HighlightContainer = styled('span')<{display?: 'block' | 'flex'}>`
  display: ${p => p.display};
  gap: ${p => p.theme.space.md};
  flex: 1;
`;

const EmptyQueryContainer = styled('span')`
  color: ${p => p.theme.tokens.content.disabled};
`;

export default DataWidgetViewerModal;
