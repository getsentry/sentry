import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {parseAsString, useQueryStates} from 'nuqs';

import {DateTime} from '@sentry/scraps/dateTime';

import {openWidgetViewerModal} from 'sentry/actionCreators/modal';
import {ChartLayersControl} from 'sentry/components/charts/chartLayersControl';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {PanelAlert} from 'sentry/components/panels/panelAlert';
import {parseQueryBuilderValue} from 'sentry/components/searchQueryBuilder/utils';
import {
  BooleanOperator,
  FilterType,
  TermOperator,
  Token,
} from 'sentry/components/searchSyntax/parser';
import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {PageFilters} from 'sentry/types/core';
import type {Confidence} from 'sentry/types/organization';
import {CAN_MARK} from 'sentry/utils/analytics';
import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import type {Sort} from 'sentry/utils/discover/fields';
import {statsPeriodToDays} from 'sentry/utils/duration/statsPeriodToDays';
import {getFieldDefinition} from 'sentry/utils/fields';
import {VisuallyCompleteWithData} from 'sentry/utils/performanceForSentry';
import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useDashboardQueryPriority} from 'sentry/views/dashboards/hooks/useDashboardQueryPriority';
import {
  isWidgetViewerPath,
  WidgetViewerQueryField,
} from 'sentry/views/dashboards/modals/widgetViewerModal/utils';
import type {DashboardFilters, Widget as TWidget} from 'sentry/views/dashboards/types';
import {
  DashboardFilterKeys,
  DisplayType,
  WidgetType,
} from 'sentry/views/dashboards/types';
import {getWidgetConfigError} from 'sentry/views/dashboards/utils/getWidgetConfigError';
import type {WidgetTimeSeries} from 'sentry/views/dashboards/utils/transformTimeSeriesResponse';
import {widgetCanUseTimeSeriesVisualization} from 'sentry/views/dashboards/utils/widgetCanUseTimeSeriesVisualization';
import type {WidgetLegendSelectionState} from 'sentry/views/dashboards/widgetLegendSelectionState';
import type {
  LegendSelection,
  TabularColumn,
} from 'sentry/views/dashboards/widgets/common/types';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {BreakdownTotal} from './breakdownTotal';
import {useWidgetChartLayers} from './useWidgetChartLayers';
import {VisualizationWidget} from './visualizationWidget';
import {WidgetCardChartContainer} from './widgetCardChartContainer';
import {
  getMenuOptions,
  useDroppedColumnsWarning,
  useTransactionsDeprecationWarning,
  withMenuActionCallback,
} from './widgetCardContextMenu';
import {WidgetFrame} from './widgetFrame';
import {readableConditions} from './widgetLLMContext';

export type OnDataFetchedParams = {
  tableResults?: TableDataWithTitle[];
  timeseriesResults?: WidgetTimeSeries[];
};

const DAYS_TO_MS = 24 * 60 * 60 * 1000;

const SESSION_DURATION_INGESTION_STOP_DATE = new Date('2023-01-12');

const SESSION_DURATION_ALERT_TEXT = tct(
  'session.duration is no longer being recorded as of [date]. Data in this widget may be incomplete.',
  {
    date: (
      <DateTime date={SESSION_DURATION_INGESTION_STOP_DATE} mode="date" year="always" />
    ),
  }
);

export const SESSION_DURATION_ALERT = (
  <PanelAlert variant="warning">{SESSION_DURATION_ALERT_TEXT}</PanelAlert>
);

type Props = {
  widget: TWidget;
  widgetLegendState: WidgetLegendSelectionState;
  widgetLimitReached: boolean;
  borderless?: boolean;
  dashboardFilters?: DashboardFilters;
  disableFullscreen?: boolean;
  disableTableActions?: boolean;
  forceDescriptionTooltip?: boolean;
  hasEditAccess?: boolean;
  index?: string;
  isPrebuiltDashboard?: boolean;
  isPreview?: boolean;
  minTableColumnWidth?: number;
  /**
   * Called with the item key whenever a context menu item is selected.
   */
  onContextMenuAction?: (key: string) => void;
  onDataFetched?: (results: OnDataFetchedParams) => void;
  onDelete?: () => void;
  onDuplicate?: () => void;
  onEdit?: () => void;
  onLegendSelectChanged?: () => void;
  onWidgetTableResizeColumn?: (columns: TabularColumn[]) => void;
  onWidgetTableSort?: (sort: Sort) => void;
  selection?: PageFilters;
  showConfidenceWarning?: boolean;
  showContextMenu?: boolean;
  showLoadingText?: boolean;
  tableItemLimit?: number;
  widgetInterval?: string;
  windowWidth?: number;
};

const widgetViewerParsers = Object.fromEntries(
  Object.values(WidgetViewerQueryField).map(field => [field, parseAsString])
);

type Data = {
  breakdownTotal?: number | null;
  confidence?: Confidence;
  dataScanned?: 'full' | 'partial';
  isSampled?: boolean | null;
  pageLinks?: string;
  sampleCount?: number;
  tableResults?: TableDataWithTitle[];
  timeseriesResults?: WidgetTimeSeries[];
};

function WidgetCard(props: Props) {
  const organization = useOrganization();
  const [data, setData] = useState<Data>();
  const [isLoadingTextVisible, setIsLoadingTextVisible] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const [, setWidgetViewerParams] = useQueryStates(widgetViewerParsers, {
    history: 'replace',
  });
  const {dashboardId: currentDashboardId} = useParams<{dashboardId: string}>();
  const {priority: dashboardQueryPriority} = useDashboardQueryPriority();
  const timeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Resolve TOP_N → AREA before capturing context (the render body mutates
  // this later, but useLLMContext needs the resolved value on first render).
  const resolvedDisplayType =
    props.widget.displayType === DisplayType.TOP_N
      ? DisplayType.AREA
      : props.widget.displayType;

  const widgetQueryError = getWidgetConfigError(props.widget);

  // Push widget metadata into the LLM context tree for Seer Explorer. The same
  // object is the context when "Ask Seer" asks about this widget.
  const widgetLLMContext = {
    title: props.widget.title,
    displayType: resolvedDisplayType,
    widgetType: props.widget.widgetType,
    queries: props.widget.queries.map(q => ({
      name: q.name,
      conditions: readableConditions(q.conditions),
      aggregates: q.aggregates,
      columns: q.columns,
      orderby: q.orderby,
    })),
    ...(widgetQueryError && {error: widgetQueryError}),
  };
  useLLMContext(widgetLLMContext);

  const {openChatPrompt} = useSeerExplorerContext();
  const askSeer = () =>
    openChatPrompt({
      prompt: props.widget.title
        ? t('What would you like to know about the "%s" widget?', props.widget.title)
        : t('What would you like to know about this widget?'),
      context: widgetLLMContext,
    });
  const canAskSeer =
    organization.features.includes('seer-explorer-chat-prompts') &&
    isSeerExplorerEnabled(organization);

  const {selection: globalSelection} = usePageFilters();
  const selection = props.selection ?? globalSelection;

  const {
    widget,
    tableItemLimit,
    windowWidth,
    dashboardFilters,
    onLegendSelectChanged,
    widgetLegendState,
    disableFullscreen,
    showConfidenceWarning,
    minTableColumnWidth,
    showLoadingText,
    onWidgetTableSort,
    onWidgetTableResizeColumn,
    disableTableActions,
    widgetInterval,
    onDataFetched,
  } = props;

  const handleDataFetched = useCallback(
    (newData: Data) => {
      if (onDataFetched) {
        onDataFetched({
          tableResults: newData.tableResults,
          timeseriesResults: newData.timeseriesResults,
        });
      }

      setData(prevData => ({...prevData, ...newData}));

      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current);
        timeoutRef.current = null;
      }
      setIsLoadingTextVisible(false);
    },
    [onDataFetched]
  );

  if (widget.displayType === DisplayType.TOP_N) {
    // oxlint-disable-next-line react/immutability
    widget.displayType = DisplayType.AREA;
  }

  const hasSessionDuration = widget.queries.some(query =>
    (query.aggregates ?? []).some(aggregate => aggregate.includes('session.duration'))
  );

  const transactionsDeprecationWarning = useTransactionsDeprecationWarning({
    widget,
    selection,
  });
  const droppedColumnsWarning = useDroppedColumnsWarning(widget);
  const sessionDurationWarning = hasSessionDuration ? SESSION_DURATION_ALERT_TEXT : null;
  const spanTimeRangeWarning = useTimeRangeWarning({widget});
  const conflictingFilterWarning = useConflictingFilterWarning({
    widget,
    dashboardFilters,
  });

  const canUseTimeseriesVisualization = widgetCanUseTimeSeriesVisualization(widget);
  const chartLayers = useWidgetChartLayers({
    widget,
    interval: widgetInterval,
    enabled: canUseTimeseriesVisualization,
    // disableFullscreen is true while creating or editing a widget.
    hidden: disableFullscreen,
  });

  const onDataFetchStart = useCallback(() => {
    // Hide the previous period's total until the new one loads.
    setData(prevData => prevData && {...prevData, breakdownTotal: undefined});

    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }

    setIsLoadingTextVisible(false);
    timeoutRef.current = setTimeout(() => {
      setIsLoadingTextVisible(true);
    }, 3000);
  }, []);

  useEffect(() => {
    return () => {
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current);
        timeoutRef.current = null;
      }
    };
  }, [timeoutRef]);

  const onCopyUrlClick =
    currentDashboardId && props.index !== undefined
      ? () => {
          const pathname = normalizeUrl(
            `/organizations/${organization.slug}/dashboard/${currentDashboardId}/widget/${props.index}/`
          );
          const params = qs.parse(location.search);
          if (!params.interval && widgetInterval) {
            params.interval = widgetInterval;
          }
          const query = qs.stringify(params);
          const widgetUrl = `${window.location.origin}${pathname}${
            query ? `?${query}` : ''
          }`;
          copyToClipboard(widgetUrl, {
            successMessage: t('Widget URL copied to clipboard'),
          });
        }
      : undefined;

  const onFullScreenViewClick = () => {
    if (isWidgetViewerPath(location.pathname)) {
      return;
    }
    if (currentDashboardId) {
      if (CAN_MARK) {
        performance.mark('dashboard.widget.fullScreenViewClick');
      }
      navigate(
        normalizeUrl({
          pathname: `/organizations/${organization.slug}/dashboard/${currentDashboardId}/widget/${props.index}/`,
          query: {
            ...location.query,
            sort:
              widget.displayType === DisplayType.TABLE
                ? widget.queries[0]?.orderby
                : location.query.sort,
          },
        }),
        {preventScrollReset: true}
      );
    } else {
      openWidgetViewerModal({
        organization,
        widget,
        dashboardFilters,
        queryPriority: dashboardQueryPriority,
        widgetInterval,
        onClose: () => {
          // Filter out Widget Viewer Modal query params when exiting the Modal
          setWidgetViewerParams(null);
        },
      });
    }
  };

  const warnings = [
    sessionDurationWarning,
    spanTimeRangeWarning,
    transactionsDeprecationWarning,
    droppedColumnsWarning,
    conflictingFilterWarning,
  ].filter(Boolean);

  const actionsDisabled = Boolean(props.isPreview);
  const actionsMessage = actionsDisabled
    ? t('This is a preview only. To edit, you must add this dashboard.')
    : undefined;

  const menuOptions = props.showContextMenu
    ? getMenuOptions(
        dashboardFilters,
        organization,
        selection,
        widget,
        props.widgetLimitReached,
        props.hasEditAccess,
        props.isPrebuiltDashboard,
        location,
        props.onDelete,
        props.onDuplicate,
        props.onEdit,
        data?.timeseriesResults,
        canAskSeer ? askSeer : undefined,
        dashboardQueryPriority
      )
    : [];
  const actions = props.onContextMenuAction
    ? withMenuActionCallback(menuOptions, props.onContextMenuAction)
    : menuOptions;

  const errorBoundaryHandler = () => {
    return (
      <Widget
        Title={<Widget.WidgetTitle title={widget.title} />}
        Visualization={
          <Widget.WidgetError
            error={t("Something went wrong with this widget, we're looking into it!")}
          />
        }
        noVisualizationPadding
      />
    );
  };

  const breakdownTotalAggregate = widget.queries[0]?.aggregates[0];
  const breakdownTotalMeta = data?.timeseriesResults?.[0]?.timeSeries.meta;
  const breakdownTotal =
    data?.breakdownTotal !== undefined &&
    breakdownTotalAggregate &&
    breakdownTotalMeta ? (
      <BreakdownTotal
        aggregate={breakdownTotalAggregate}
        meta={breakdownTotalMeta}
        selection={selection}
        value={data.breakdownTotal}
      />
    ) : undefined;

  if (canUseTimeseriesVisualization) {
    // Legend state requires a stable widget ID to persist to the URL.
    // Unsaved widgets (no ID yet, e.g. in the widget builder preview) skip this.
    const legendSelectionForWidget = widget.id
      ? widgetLegendState.getWidgetSelectionState(widget)
      : undefined;

    const handleLegendSelectionChange = widget.id
      ? (legendState: LegendSelection) => {
          widgetLegendState.setWidgetSelectionState(legendState, widget);
          onLegendSelectChanged?.();
        }
      : undefined;

    return (
      <ErrorBoundary customComponent={errorBoundaryHandler}>
        <VisuallyCompleteWithData
          id="DashboardList-FirstWidgetCard"
          hasData={
            ((data?.tableResults?.length || data?.timeseriesResults?.length) ?? 0) > 0
          }
          disabled={Number(props.index) !== 0}
        >
          <WidgetFrame
            title={widget.title}
            description={widget.description}
            warnings={warnings}
            actionsDisabled={actionsDisabled}
            error={widgetQueryError}
            actionsMessage={actionsMessage}
            actions={actions}
            noVisualizationPadding={canUseTimeseriesVisualization}
            onCopyUrlClick={onCopyUrlClick}
            onFullScreenViewClick={disableFullscreen ? undefined : onFullScreenViewClick}
            borderless={props.borderless}
            revealTooltip={props.forceDescriptionTooltip ? 'always' : undefined}
            headerActions={
              chartLayers.layerControl && (
                <ChartLayersControl triggerLabel="icon" {...chartLayers.layerControl} />
              )
            }
            titleSummary={breakdownTotal}
          >
            <VisualizationWidget
              widget={widget}
              selection={selection}
              dashboardFilters={dashboardFilters}
              onDataFetched={handleDataFetched}
              onDataFetchStart={onDataFetchStart}
              tableItemLimit={tableItemLimit}
              widgetInterval={widgetInterval}
              showConfidenceWarning={showConfidenceWarning}
              legendSelection={legendSelectionForWidget}
              onLegendSelectionChange={handleLegendSelectionChange}
              showReleases={chartLayers.showReleases}
              showConfidence={chartLayers.showConfidence}
              droppedData={chartLayers.droppedData.band}
              isDroppedDataLoading={chartLayers.droppedData.isLoading}
              annotationCounts={chartLayers.annotationCounts}
              pinnedAnnotations={chartLayers.pinnedAnnotations}
              isAnnotationsLoading={chartLayers.isAnnotationsLoading}
              onAnnotationClick={chartLayers.onAnnotationClick}
            />
          </WidgetFrame>
        </VisuallyCompleteWithData>
      </ErrorBoundary>
    );
  }

  return (
    <ErrorBoundary customComponent={errorBoundaryHandler}>
      <VisuallyCompleteWithData
        id="DashboardList-FirstWidgetCard"
        hasData={
          ((data?.tableResults?.length || data?.timeseriesResults?.length) ?? 0) > 0
        }
        disabled={Number(props.index) !== 0}
      >
        <WidgetFrame
          title={widget.title}
          description={
            widget.displayType === DisplayType.TEXT ? undefined : widget.description
          }
          warnings={warnings}
          actionsDisabled={actionsDisabled}
          error={widgetQueryError}
          actionsMessage={actionsMessage}
          actions={actions}
          onCopyUrlClick={onCopyUrlClick}
          onFullScreenViewClick={disableFullscreen ? undefined : onFullScreenViewClick}
          borderless={props.borderless}
          revealTooltip={props.forceDescriptionTooltip ? 'always' : undefined}
          noVisualizationPadding
        >
          <WidgetCardChartContainer
            selection={selection}
            widget={widget}
            tableItemLimit={tableItemLimit}
            windowWidth={windowWidth}
            onDataFetched={handleDataFetched}
            dashboardFilters={dashboardFilters}
            minTableColumnWidth={minTableColumnWidth}
            onDataFetchStart={onDataFetchStart}
            showLoadingText={showLoadingText && isLoadingTextVisible}
            onWidgetTableSort={onWidgetTableSort}
            onWidgetTableResizeColumn={onWidgetTableResizeColumn}
            disableTableActions={disableTableActions}
          />
        </WidgetFrame>
      </VisuallyCompleteWithData>
    </ErrorBoundary>
  );
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing wrapped default export.
export default registerLLMContext('widget', WidgetCard);

function useTimeRangeWarning({widget}: {widget: TWidget}) {
  const {
    selection: {datetime},
  } = usePageFilters();
  const useRetentionLimit =
    getOverride('react-hook:use-dashboard-dataset-retention-limit') ?? (() => null);
  // oxlint-disable-next-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const retentionLimitDays = useRetentionLimit({
    dataset: widget.widgetType ?? WidgetType.ERRORS,
  });
  // Capture now once per mount instead of reading it during render
  const [now] = useState(() => Date.now());

  if (!retentionLimitDays) {
    return null;
  }

  // Number of days from now using the stats period
  const statsPeriodDaysFromNow = statsPeriodToDays(
    datetime.period,
    datetime.start,
    datetime.end
  );

  // Convert the number of days to ms so we can get an end date to check if the
  // widget is querying more than its retention allows
  const statsPeriodToEnd = new Date(now - statsPeriodDaysFromNow * DAYS_TO_MS);
  const retentionLimitDate = new Date(now - retentionLimitDays * DAYS_TO_MS);
  if (
    (retentionLimitDate && datetime.end && retentionLimitDate > datetime.end) ||
    (retentionLimitDate && statsPeriodToEnd && retentionLimitDate > statsPeriodToEnd)
  ) {
    return tct(
      "You've selected a time range longer than the retention period for some datasets. Data older than [numDays] days may be unavailable.",
      {numDays: retentionLimitDays}
    );
  }

  return null;
}

type TextFilterToken = {
  filter: FilterType;
  key: {text: string};
  negated: boolean;
  operator: TermOperator;
  value: {
    type: Token;
    items?: Array<{value: {value: string} | null}>;
    value?: string;
  };
};

/** Whether `candidate` matches a search value pattern, where `*` is a wildcard. */
function matchesValuePattern(pattern: string, candidate: string): boolean {
  const regex = pattern
    .split('*')
    .map(part => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .join('.*');
  // Case-insensitive so that an unclear comparison leans towards not warning.
  return new RegExp(`^${regex}$`, 'i').test(candidate);
}

function textFilterValues(token: TextFilterToken): string[] | null {
  if (token.value.type === Token.VALUE_TEXT && token.value.value !== undefined) {
    return [token.value.value];
  }
  if (token.value.type === Token.VALUE_TEXT_LIST && token.value.items) {
    const values: string[] = [];
    for (const item of token.value.items) {
      const value = item.value?.value;
      if (value === undefined) {
        return null;
      }
      values.push(value);
    }
    return values;
  }
  return null;
}

/**
 * The exact values a filter allows, or null when it does not pin the key to a
 * known set of values (a wildcard, a negation, a non-text filter, ...).
 */
function exactFilterValues(token: TextFilterToken): string[] | null {
  if (
    token.negated ||
    (token.filter !== FilterType.TEXT && token.filter !== FilterType.TEXT_IN) ||
    (token.operator !== TermOperator.DEFAULT && token.operator !== TermOperator.EQUAL)
  ) {
    return null;
  }
  const values = textFilterValues(token);
  if (!values || values.length === 0 || values.some(value => value.includes('*'))) {
    return null;
  }
  return values;
}

/**
 * Whether `candidate` passes a text filter, or null when that cannot be
 * decided here (a non-text filter, a regex, ...).
 */
function filterMatchesValue(token: TextFilterToken, candidate: string): boolean | null {
  if (token.filter !== FilterType.TEXT && token.filter !== FilterType.TEXT_IN) {
    return null;
  }
  const values = textFilterValues(token);
  if (!values || values.length === 0) {
    return null;
  }

  let result: boolean;
  switch (token.operator) {
    case TermOperator.DEFAULT:
    case TermOperator.EQUAL:
      result = values.some(value => matchesValuePattern(value, candidate));
      break;
    case TermOperator.NOT_EQUAL:
      result = !values.some(value => matchesValuePattern(value, candidate));
      break;
    case TermOperator.CONTAINS:
      result = values.some(value => matchesValuePattern(`*${value}*`, candidate));
      break;
    case TermOperator.DOES_NOT_CONTAIN:
      result = !values.some(value => matchesValuePattern(`*${value}*`, candidate));
      break;
    case TermOperator.STARTS_WITH:
      result = values.some(value => matchesValuePattern(`${value}*`, candidate));
      break;
    case TermOperator.DOES_NOT_START_WITH:
      result = !values.some(value => matchesValuePattern(`${value}*`, candidate));
      break;
    case TermOperator.ENDS_WITH:
      result = values.some(value => matchesValuePattern(`*${value}`, candidate));
      break;
    case TermOperator.DOES_NOT_END_WITH:
      result = !values.some(value => matchesValuePattern(`*${value}`, candidate));
      break;
    default:
      return null;
  }
  return token.negated ? !result : result;
}

/**
 * Whether two filters on the same key can never both match. This only claims
 * a conflict when one side pins the key to exact values and every one of
 * those values fails the other side, so compatible narrowing (a global
 * `app_domain` ends-with `.nl` plus a widget ends-with `example.nl`) does
 * not warn.
 */
function filtersConflict(a: TextFilterToken, b: TextFilterToken): boolean {
  const exactA = exactFilterValues(a);
  if (exactA?.every(value => filterMatchesValue(b, value) === false)) {
    return true;
  }
  const exactB = exactFilterValues(b);
  return exactB?.every(value => filterMatchesValue(a, value) === false) ?? false;
}

function parseTextFilters(conditions: string): TextFilterToken[] {
  const parseResult = parseQueryBuilderValue(conditions, key =>
    getFieldDefinition(key)
  );
  if (!parseResult) {
    return [];
  }
  // With a top-level OR no single filter has to match, so a conflict with
  // one branch does not make the widget empty.
  if (
    parseResult.some(
      token => token.type === Token.LOGIC_BOOLEAN && token.value === BooleanOperator.OR
    )
  ) {
    return [];
  }
  return parseResult
    .filter(token => token.type === Token.FILTER)
    .map(token => token as unknown as TextFilterToken);
}

// Displays a warning message if a widget filter and a global filter on the
// same key cannot both match, which would leave the widget empty. Merely
// filtering on the same key is not a conflict: the query ANDs both filters,
// so a widget filter that narrows the global one is fine.
function useConflictingFilterWarning({
  widget,
  dashboardFilters,
}: {
  dashboardFilters: DashboardFilters | undefined;
  widget: TWidget;
}) {
  const conflictingFilterKeys = useMemo(() => {
    if (!dashboardFilters) {
      return [];
    }

    const widgetFilters = widget.queries.flatMap(query =>
      parseTextFilters(query.conditions)
    );
    const globalFilters = (
      dashboardFilters[DashboardFilterKeys.GLOBAL_FILTER] ?? []
    )
      .filter(filter => filter.dataset === widget.widgetType && filter.value !== '')
      .flatMap(filter => parseTextFilters(filter.value));

    const conflicting: string[] = [];
    for (const globalFilter of globalFilters) {
      const key = globalFilter.key.text;
      if (
        !conflicting.includes(key) &&
        widgetFilters.some(
          widgetFilter =>
            widgetFilter.key.text === key && filtersConflict(widgetFilter, globalFilter)
        )
      ) {
        conflicting.push(key);
      }
    }
    return conflicting;
  }, [widget.queries, widget.widgetType, dashboardFilters]);

  if (conflictingFilterKeys.length > 0) {
    return tct('[strong:Filter conflicts:] [filters]', {
      strong: <strong />,
      filters: conflictingFilterKeys.join(', '),
    });
  }

  return null;
}

export const WidgetDescription = styled('small')`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: ${p => p.theme.tokens.content.secondary};
`;
