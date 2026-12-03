import type {ComponentProps, SyntheticEvent} from 'react';
import {Fragment, memo, useCallback, useMemo, useState} from 'react';
import {useTheme} from '@emotion/react';
import {IconAdd} from '@sentry/icons/add';
import {IconChevron} from '@sentry/icons/chevron';
import {IconJson} from '@sentry/icons/json';
import {IconPin} from '@sentry/icons/pin';
import {IconSubtract} from '@sentry/icons/subtract';
import {IconTerminal} from '@sentry/icons/terminal';
import {IconWarning} from '@sentry/icons/warning';
import {useMutation, type UseQueryResult} from '@tanstack/react-query';
import classNames from 'classnames';
import omit from 'lodash/omit';

import {Button, LinkButton} from '@sentry/scraps/button';
import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {Flex} from '@sentry/scraps/layout';

import {AnsiText} from 'sentry/components/ansiText';
import {EmptyStreamWrapper} from 'sentry/components/emptyStateWarning';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {useCaseInsensitivity} from 'sentry/components/searchQueryBuilder/hooks';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {escapeDoubleQuotes} from 'sentry/utils';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {toSplicedSorted} from 'sentry/utils/array/toSplicedSorted';
import {normalizeTimestampToSeconds} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import type {EventsMetaType} from 'sentry/utils/discover/eventView';
import {FieldValueType} from 'sentry/utils/fields';
import {encodeSort} from 'sentry/utils/queryString';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {getPageUrlWithParams} from 'sentry/utils/url/getPageUrlWithParams';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {useProjects} from 'sentry/utils/useProjects';
import {useUser} from 'sentry/utils/useUser';
import {
  Actions,
  CellAction,
  copyToClipboard,
} from 'sentry/views/discover/table/cellAction';
import type {TableColumn} from 'sentry/views/discover/table/types';
import {AttributesTree} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';
import {
  useLogsAutoRefreshEnabled,
  useSetLogsAutoRefresh,
} from 'sentry/views/explore/contexts/logs/logsAutoRefreshContext';
import {
  LOGS_ANCHOR_TIMESTAMP_KEY,
  LOGS_QUERY_KEY,
  LOGS_ROW_ID_KEY,
} from 'sentry/views/explore/contexts/logs/logsPageParams';
import {logsTimestampDescendingSortBy} from 'sentry/views/explore/contexts/logs/sortBys';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {
  getScalarAttributeValue,
  usePrefetchTraceItemDetailsOnHover,
  usePrefetchTraceItemDetailsOnMount,
  type TraceItemAttributeScalarValue,
  type TraceItemDetailsResponse,
  type TraceItemResponseAttribute,
} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {
  DEFAULT_TRACE_ITEM_HOVER_TIMEOUT,
  DEFAULT_TRACE_ITEM_HOVER_TIMEOUT_WITH_AUTO_REFRESH,
  HiddenLogDetailFields,
} from 'sentry/views/explore/logs/constants';
import type {RendererExtra} from 'sentry/views/explore/logs/fieldRenderers';
import {
  LogAttributesRendererMap,
  LogBodyRenderer,
  LogFieldRenderer,
  SeverityCircleRenderer,
} from 'sentry/views/explore/logs/fieldRenderers';
import {useLogsFrozenIsFrozen} from 'sentry/views/explore/logs/logsFrozenContext';
import {useLogsAnalyticsPageSource} from 'sentry/views/explore/logs/logsQueryParamsProvider';
import {useLogsPinning} from 'sentry/views/explore/logs/pinning/useLogsPinning';
import {
  DetailsBody,
  DetailsContent,
  DetailsWrapper,
  getLogColors,
  LogAttributeTreeWrapper,
  ErrorRowIconGroup,
  LogDetailTableActionsButtonBar,
  LogDetailTableActionsCell,
  LogDetailTableBodyCell,
  LogErrorLabelCell,
  LogFirstCellContent,
  LogsTableBodyFirstCell,
  LogTableBodyCell,
  LogTableRow,
  LogPinButton,
  StyledChevronButton,
  TraceIconStyleWrapper,
} from 'sentry/views/explore/logs/styles';
import {
  OurLogKnownFieldKey,
  type OurLogsResponseItem,
} from 'sentry/views/explore/logs/types';
import {useExploreLogsTableRow} from 'sentry/views/explore/logs/useExploreLogsTableRow';
import {useLogAttributesTreeActions} from 'sentry/views/explore/logs/useLogAttributesTreeActions';
import {
  adjustAliases,
  getLogRowItem,
  getLogRowTimestampMillis,
  getLogSeverityLevel,
  getLogsUrl,
  getTimeBasedSortBy,
  isPseudoLogResponseItem,
  isRegularLogResponseItem,
  ourlogToJson,
} from 'sentry/views/explore/logs/utils';
import type {ReplayEmbeddedTableOptions} from 'sentry/views/explore/logs/utils/logsReplayUtils';
import {
  useAddSearchFilter,
  useQueryParamsFields,
  useQueryParamsSearch,
  useQueryParamsSortBys,
} from 'sentry/views/explore/queryParams/context';
import {TraceItemDataset} from 'sentry/views/explore/types';
import {getExploreUrl} from 'sentry/views/explore/utils';
import {TraceIcons} from 'sentry/views/performance/traceDetails/traceIcons';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {getAddInboundFilterAvailability} from 'sentry/views/settings/project/projectFilters/addInboundFilterAvailability';

import {getMessageFilter, type MessageFilter} from './getMessageFilter';

type LogsRowProps = {
  dataRow: OurLogsResponseItem;
  highlightTerms: string[];
  meta: EventsMetaType | undefined;
  sharedHoverTimeoutRef: React.MutableRefObject<NodeJS.Timeout | null>;
  blockRowExpanding?: boolean;
  embedded?: boolean;
  embeddedOptions?: {openWithExpandedIds?: string[]; replay?: ReplayEmbeddedTableOptions};
  errorRow?: TraceTree.TraceErrorIssue;
  expansionKey?: string;
  isExpanded?: boolean;
  isHighlighted?: boolean;
  isHoverLinked?: boolean;
  isPinned?: boolean;
  logEnd?: string;
  logStart?: string;
  onCollapse?: (logItemId: string) => void;
  onEmbeddedRowClick?: (logItemId: string, event: React.MouseEvent) => void;
  onExpand?: (logItemId: string) => void;
  onExpandHeight?: (logItemId: string, estimatedHeight: number) => void;
  onScrollToLog?: (dataRow: OurLogsResponseItem) => void;
  routingHint?: string;
  setHoveredRowId?: (logItemId: string | null) => void;
  showCellActions?: boolean;
  showExploreConnectedSpansLink?: boolean;
  togglePinnedRow?: (logItemId: string) => void;
};

const ALLOWED_CELL_ACTIONS: Actions[] = [
  Actions.ADD,
  Actions.EXCLUDE,
  Actions.COPY_TO_CLIPBOARD,
  Actions.COPY_LINK,
];
const EXPLORE_CONNECTED_SPANS_REFERRER = 'trace-logs-table-similar-spans';

function getExploreConnectedSpansUrl({
  message,
  organization,
  selection,
}: {
  message: string;
  organization: Organization;
  selection: PageFilters;
}) {
  return getExploreUrl({
    organization,
    selection: {
      ...selection,
      datetime: {period: '24h', start: null, end: null, utc: selection.datetime.utc},
    },
    mode: Mode.SAMPLES,
    referrer: EXPLORE_CONNECTED_SPANS_REFERRER,
    crossEvents: [
      {
        type: 'logs',
        query: `${OurLogKnownFieldKey.MESSAGE}:"${escapeDoubleQuotes(message)}"`,
      },
    ],
  });
}

function getExploreConnectedSpansMenuItems({
  message,
  onResolveMessage,
  organization,
  selection,
  showExploreConnectedSpansLink,
}: {
  message: string | number | null | undefined;
  /**
   * Set while the untruncated message has not loaded. The item resolves the
   * message on click rather than linking to a query built from a shortened one,
   * so it trades the href for correctness only for as long as that lasts.
   */
  onResolveMessage: (() => void) | undefined;
  organization: Organization;
  selection: PageFilters;
  showExploreConnectedSpansLink?: boolean;
}): MenuItemProps[] {
  const messageString = String(message ?? '');

  if (!showExploreConnectedSpansLink || messageString.length === 0) {
    return [];
  }

  return [
    {
      key: 'explore-connected-spans',
      label: t('Explore connected spans'),
      ...(onResolveMessage
        ? {onAction: onResolveMessage}
        : {
            to: getExploreConnectedSpansUrl({
              message: messageString,
              organization,
              selection,
            }),
          }),
    },
  ];
}

async function openCustomFilterModalFromLog(project: Project, message: string) {
  const {getFilterDraftFromLog, openCustomFilterModal} =
    await import('sentry/views/settings/project/projectFilters/customFilterModal');
  openCustomFilterModal({
    project,
    initialValues: getFilterDraftFromLog(message),
    draftSource: 'log',
  });
}

function isInsideButton(element: Element | null): boolean {
  let i = 10;
  while (element && i > 0) {
    i -= 1;
    if (
      element instanceof HTMLButtonElement ||
      element.getAttribute('role') === 'button'
    ) {
      return true;
    }
    element = element.parentElement;
  }
  return false;
}

export const LogRowContent = memo(function LogRowContentImpl({
  dataRow,
  routingHint,
  embedded = false,
  embeddedOptions,
  highlightTerms,
  meta,
  errorRow,
  sharedHoverTimeoutRef,
  isExpanded,
  onExpand,
  onCollapse,
  expansionKey: expansionKeyProp,
  onExpandHeight,
  blockRowExpanding,
  onEmbeddedRowClick,
  logStart,
  logEnd,
  isPinned,
  isHoverLinked,
  isHighlighted,
  setHoveredRowId,
  togglePinnedRow,
  onScrollToLog,
  showCellActions,
  showExploreConnectedSpansLink,
}: LogsRowProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const logsPinning = useLogsPinning();
  const fields = useQueryParamsFields();
  const search = useQueryParamsSearch();
  const sortBys = useQueryParamsSortBys();
  const projects = useProjects();

  const autorefreshEnabled = useLogsAutoRefreshEnabled();
  const setAutorefresh = useSetLogsAutoRefresh();
  const isFrozen = useLogsFrozenIsFrozen();

  const rowId = String(dataRow[OurLogKnownFieldKey.ID]);
  const expansionKey = expansionKeyProp ?? rowId;

  const [shouldRenderHoverElements, setShouldRenderHoverElements] = useState(isPinned);

  // This only applies in embedded views where clicking doesn't expand row details.
  function onClick(event: SyntheticEvent) {
    if (onEmbeddedRowClick && event.nativeEvent instanceof MouseEvent) {
      event.preventDefault();
      onEmbeddedRowClick(rowId, event as React.MouseEvent);
      return;
    }
  }

  function onPointerUp(event: SyntheticEvent) {
    // do not expand the context menu if...
    if (event.target instanceof Element) {
      // ... you clicked a button or a dropdown menu
      if (isInsideButton(event.target) || event.target.closest('[role="menu"]')) {
        return;
      }

      // ... you clicked outside the row (e.g. a portal button)
      if (
        !(event.currentTarget instanceof Node) ||
        !event.currentTarget.contains(event.target)
      ) {
        return;
      }
    }

    if (window.getSelection()?.toString() === '') {
      toggleExpanded();
    }
  }

  const analyticsPageSource = useLogsAnalyticsPageSource();
  const [_expanded, setExpanded] = useState(false);
  const expanded = isExpanded ?? _expanded;
  const isPseudoRow = isPseudoLogResponseItem(dataRow);
  const isErrorRow = !!errorRow;

  function onErrorRowClick() {
    if (!errorRow) {
      return;
    }
    navigate(
      normalizeUrl(
        `/organizations/${organization.slug}/issues/${errorRow.issue_id}/events/${errorRow.event_id}/`
      )
    );
  }

  function toggleExpanded() {
    if (onExpand) {
      if (isExpanded) {
        onCollapse?.(expansionKey);
      } else {
        onExpand?.(expansionKey);
      }
    } else {
      setExpanded(e => !e);
    }
    if (!isExpanded && autorefreshEnabled) {
      setAutorefresh('paused');
    }

    trackAnalytics('logs.table.row_expanded', {
      log_id: rowId,
      page_source: analyticsPageSource,
      organization,
    });
  }

  const addSearchFilter = useAddSearchFilter();
  const {copy} = useCopyToClipboard();
  const theme = useTheme();

  const severityNumber = dataRow[OurLogKnownFieldKey.SEVERITY_NUMBER];
  const severityText = dataRow[OurLogKnownFieldKey.SEVERITY];
  const projectId = dataRow[OurLogKnownFieldKey.PROJECT_ID];
  const project = projects.projects.find(p => p.id === String(projectId));
  const projectSlug = project?.slug ?? '';

  const level = getLogSeverityLevel(
    typeof severityNumber === 'number' ? severityNumber : null,
    typeof severityText === 'string' ? severityText : null
  );
  const logColors = getLogColors(level, theme);
  const prefetchTimeout = autorefreshEnabled
    ? DEFAULT_TRACE_ITEM_HOVER_TIMEOUT_WITH_AUTO_REFRESH
    : DEFAULT_TRACE_ITEM_HOVER_TIMEOUT;
  const logTimestampSeconds = isRegularLogResponseItem(dataRow)
    ? getLogRowTimestampMillis(dataRow) / 1000
    : null;
  const {
    fetchTraceItemDetails,
    hoverProps,
    prefetch,
    isProjectReady,
    isTraceItemDetailsPending,
    traceItemMeta,
    traceItemAttributes,
  } = usePrefetchTraceItemDetailsOnHover({
    traceItemId: rowId,
    projectId: String(dataRow[OurLogKnownFieldKey.PROJECT_ID]),
    traceId: String(dataRow[OurLogKnownFieldKey.TRACE_ID]),
    traceItemType: TraceItemDataset.LOGS,
    referrer: 'api.explore.log-item-details',
    timestamp: logTimestampSeconds,
    routingHint,
    sharedHoverTimeoutRef,
    timeout: prefetchTimeout,
  });
  usePrefetchTraceItemDetailsOnMount({prefetch, enabled: isHighlighted, isProjectReady});
  const [caseInsensitivity] = useCaseInsensitivity();

  // The table asks the API to truncate long strings for display, so the rendered
  // cell value can be cut short. Trace item details come back untruncated.
  async function resolveFullCellValue(field: string, cellValue: string | number) {
    if (typeof cellValue !== 'string') {
      return cellValue;
    }

    const attributes = traceItemAttributes ?? (await fetchTraceItemDetails())?.attributes;
    const fullValue = attributes?.find(attribute => attribute.name === field)?.value;

    return typeof fullValue === 'string' ? fullValue : cellValue;
  }

  function filterOnValue(field: string, value: string | number, negated: boolean) {
    const filter = getMessageFilter(field, dataRow, value);
    addSearchFilter({key: filter.key, value: filter.value, negated});
  }

  function exploreConnectedSpansFor(message: string | number) {
    navigate(
      getExploreConnectedSpansUrl({message: String(message), organization, selection})
    );
  }

  const copyCellValue = useMutation({
    mutationFn: ({cellValue, field}: {cellValue: string | number; field: string}) =>
      resolveFullCellValue(field, cellValue),
    onSuccess: value => copyToClipboard(value),
    onError: (_error, {cellValue}) => copyToClipboard(cellValue),
  });

  const exploreConnectedSpans = useMutation({
    mutationFn: ({cellValue, field}: {cellValue: string | number; field: string}) =>
      resolveFullCellValue(field, cellValue),
    onSuccess: value => exploreConnectedSpansFor(value),
    onError: (_error, {cellValue}) => exploreConnectedSpansFor(cellValue),
  });

  // Filters on logs need logs ingestion as well as the shared inbound filter
  // gating, otherwise the API rejects the `log` data type. The action has its
  // own flag so it can roll out separately from the other in-product flows.
  // Unlike the issue and release menus, the logs table hides the action
  // instead of disabling it when the plan or the user's access rules it out.
  const addInboundFilterAvailability =
    project &&
    organization.features.includes('ourlogs-ingestion') &&
    organization.features.includes('inbound-filters-log-message-menu')
      ? getAddInboundFilterAvailability(organization, project)
      : undefined;
  const canAddInboundFilter =
    addInboundFilterAvailability?.isVisible === true &&
    addInboundFilterAvailability.disabledReason === undefined;

  const addInboundFilter = useMutation({
    mutationFn: ({cellValue, field}: {cellValue: string | number; field: string}) =>
      resolveFullCellValue(field, cellValue),
    onSuccess: value => {
      if (project) {
        openCustomFilterModalFromLog(project, String(value));
      }
    },
    onError: (_error, {cellValue}) => {
      if (project) {
        openCustomFilterModalFromLog(project, String(cellValue));
      }
    },
  });

  const filterOnCellValue = useMutation({
    mutationFn: ({
      cellValue,
      field,
    }: {
      cellValue: string | number;
      field: string;
      negated: boolean;
    }) => resolveFullCellValue(field, cellValue),
    onSuccess: (value, {field, negated}) => filterOnValue(field, value, negated),
    onError: (_error, {cellValue, field, negated}) =>
      filterOnValue(field, cellValue, negated),
  });

  const observedTimestamp = traceItemAttributes?.find(
    a => a.name === OurLogKnownFieldKey.OBSERVED_TIMESTAMP_NANOS
  );

  // The table asks the API to truncate long strings for display, so the row's
  // message can be cut short. Trace item details come back untruncated, and
  // hovering the row prefetches them before the cell actions are reachable.
  const fullMessage = traceItemAttributes?.find(
    a => a.name === OurLogKnownFieldKey.MESSAGE
  )?.value;

  const rendererExtra: RendererExtra = {
    highlightTerms,
    caseSensitiveHighlighting: !caseInsensitivity,
    datetime: selection.datetime,
    isTraceItemDetailsPending,
    logColors,
    useFullSeverityText: false,
    location,
    navigate,
    organization,
    attributes: {
      ...dataRow,
      ...(observedTimestamp && {
        [OurLogKnownFieldKey.OBSERVED_TIMESTAMP_PRECISE]: String(observedTimestamp.value),
      }),
    },
    attributeTypes: meta?.fields ?? {},
    theme,
    projectSlug,
    meta,
    project,
    traceItemMeta,
    timestampRelativeTo: embeddedOptions?.replay?.timestampRelativeTo,
    onReplayTimeClick: embeddedOptions?.replay?.onReplayTimeClick,
    logStart,
    logEnd,
  };

  const rowInteractProps: ComponentProps<typeof LogTableRow> = isErrorRow
    ? {onClick: onErrorRowClick, isClickable: true}
    : isPseudoRow
      ? {isClickable: false}
      : blockRowExpanding
        ? onEmbeddedRowClick
          ? {...hoverProps, onClick, isClickable: true}
          : {...hoverProps}
        : {...hoverProps, onPointerUp, onTouchEnd: onPointerUp, isClickable: true};

  const scrollToLogMenuItems: MenuItemProps[] = onScrollToLog
    ? [
        {
          key: 'scroll-to-log',
          label: t('Scroll to log'),
          onAction: () => {
            trackAnalytics('logs.table.pinned_row_scrolled_to', {
              log_id: rowId,
              organization,
            });
            onScrollToLog(dataRow);
          },
        },
      ]
    : [];

  const traceId = dataRow[OurLogKnownFieldKey.TRACE_ID];
  const traceContextQuery = traceId
    ? MutableSearch.fromQueryObject({
        [OurLogKnownFieldKey.TRACE_ID]: String(traceId),
      }).formatString()
    : undefined;

  function getViewInContextMenuItem(
    context: 'trace' | 'time',
    query: string | undefined
  ): MenuItemProps {
    return {
      key: `view-in-${context}-context`,
      label: context === 'trace' ? t('View in trace context') : t('View in time context'),
      externalHref: getLogsUrl({
        organization,
        selection,
        query,
        field: fields.includes(OurLogKnownFieldKey.TIMESTAMP)
          ? fields
          : [OurLogKnownFieldKey.TIMESTAMP, ...fields],
        sortBy: encodeSort(getTimeBasedSortBy(sortBys) ?? logsTimestampDescendingSortBy),
        pinnedRowIds: Array.from(
          new Set([...(logsPinning?.getPinnedRowIds() ?? []), rowId])
        ),
        rowId,
        anchorTimestamp: String(dataRow[OurLogKnownFieldKey.TIMESTAMP_PRECISE]),
      }),
      onAction: () => {
        trackAnalytics('logs.table.row_viewed_in_context', {
          context,
          log_id: rowId,
          organization,
        });
      },
    };
  }

  const viewInContextMenuItems: MenuItemProps[] = isFrozen
    ? []
    : [
        ...(search.isEmpty() ? [] : [getViewInContextMenuItem('time', undefined)]),
        ...(traceContextQuery && search.formatString() !== traceContextQuery
          ? [getViewInContextMenuItem('trace', traceContextQuery)]
          : []),
      ];

  const message = dataRow[OurLogKnownFieldKey.MESSAGE];

  const exploreConnectedSpansMenuItems = getExploreConnectedSpansMenuItems({
    message: typeof fullMessage === 'string' ? fullMessage : message,
    onResolveMessage:
      typeof fullMessage === 'string'
        ? undefined
        : () =>
            exploreConnectedSpans.mutate({
              cellValue: message ?? '',
              field: OurLogKnownFieldKey.MESSAGE,
            }),
    organization,
    selection,
    showExploreConnectedSpansLink,
  });

  const addInboundFilterMenuItems: MenuItemProps[] = canAddInboundFilter
    ? [
        {
          key: 'add-inbound-filter',
          label: t('Add Inbound Filter'),
          onAction: () => {
            trackAnalytics('logs.table.add_inbound_filter_clicked', {
              log_id: rowId,
              organization,
            });
            addInboundFilter.mutate({
              cellValue: message ?? '',
              field: OurLogKnownFieldKey.MESSAGE,
            });
          },
        },
      ]
    : [];

  const messageMenuItems = [
    ...exploreConnectedSpansMenuItems,
    ...addInboundFilterMenuItems,
  ];

  const buttonSize = 'xs';
  const chevronIcon = (
    <IconChevron size={buttonSize} direction={expanded ? 'down' : 'right'} />
  );

  let replayTimeClasses = {};
  if (
    embeddedOptions?.replay?.displayReplayTimeIndicator &&
    embeddedOptions.replay.timestampRelativeTo &&
    isRegularLogResponseItem(dataRow)
  ) {
    const logTimestamp = getLogRowTimestampMillis(dataRow);
    const offsetMs = logTimestamp - embeddedOptions.replay.timestampRelativeTo;

    const currentTime = embeddedOptions.replay.currentTime ?? 0;
    const currentHoverTime = embeddedOptions.replay.currentHoverTime;

    const hasOccurred = currentTime >= offsetMs;
    const isBeforeHover = currentHoverTime === undefined || currentHoverTime >= offsetMs;

    replayTimeClasses = {
      beforeCurrentTime: hasOccurred,
      afterCurrentTime: !hasOccurred,
      beforeHoverTime: currentHoverTime !== undefined && isBeforeHover,
      afterHoverTime: currentHoverTime !== undefined && !isBeforeHover,
    };
  }

  return (
    <Fragment>
      <LogTableRow
        data-test-id="log-table-row"
        data-row-hover-linked={isHoverLinked}
        data-row-linked={isHighlighted}
        highlighted={isPseudoRow}
        error={isErrorRow}
        pinned={isPinned}
        {...omit(rowInteractProps, 'className')}
        className={classNames(rowInteractProps.className, replayTimeClasses)}
        onMouseEnter={e => {
          setShouldRenderHoverElements(true);
          rowInteractProps.onMouseEnter?.(e);
          if (isPinned) {
            setHoveredRowId?.(rowId);
          }
        }}
        onMouseLeave={e => {
          rowInteractProps.onMouseLeave?.(e);
          if (isPinned) {
            setHoveredRowId?.(null);
          }
        }}
      >
        <LogsTableBodyFirstCell key="first">
          <LogFirstCellContent>
            {isPseudoRow || isErrorRow ? (
              <span className="log-table-row-pseudo-row-chevron-replacement" />
            ) : blockRowExpanding ? null : shouldRenderHoverElements ? (
              <StyledChevronButton
                icon={<IconChevron size="xs" direction={expanded ? 'down' : 'right'} />}
                aria-label={t('Toggle trace details')}
                aria-expanded={expanded}
                size="zero"
                variant="transparent"
                onClick={() => toggleExpanded()}
              />
            ) : (
              <span className="log-table-row-chevron-button">{chevronIcon}</span>
            )}
            {isErrorRow ? (
              <ErrorRowIconGroup align="center" gap="sm">
                <TraceIconStyleWrapper>
                  <div className={`TraceIcon ${errorRow.level ?? 'error'}`}>
                    <TraceIcons.Icon event={errorRow} />
                  </div>
                </TraceIconStyleWrapper>
                {project ? (
                  <ProjectBadge project={project} avatarSize={12} hideName />
                ) : null}
              </ErrorRowIconGroup>
            ) : isPseudoRow ? (
              <Flex align="center" justify="center" gap="sm">
                <TraceIconStyleWrapper>
                  <div className="TraceIcon error">
                    <TraceIcons.Fire />
                  </div>
                </TraceIconStyleWrapper>
              </Flex>
            ) : (
              <Fragment>
                <SeverityCircleRenderer extra={rendererExtra} meta={meta} />
                {project ? (
                  <ProjectBadge project={project} avatarSize={12} hideName />
                ) : null}
              </Fragment>
            )}
          </LogFirstCellContent>
        </LogsTableBodyFirstCell>
        {isErrorRow ? (
          <LogErrorLabelCell data-test-id="log-table-cell-error">
            <AnsiText>{String(dataRow[OurLogKnownFieldKey.MESSAGE] ?? '')}</AnsiText>
          </LogErrorLabelCell>
        ) : (
          fields?.map((field, index) => {
            const pin =
              togglePinnedRow && index === fields.length - 1 ? (
                <LogPinButton
                  aria-label={isPinned ? t('Unpin log row') : t('Pin log row')}
                  icon={
                    <IconPin
                      isSolid={isPinned}
                      variant={isPinned ? 'accent' : 'primary'}
                    />
                  }
                  isPinned={isPinned}
                  onClick={(e: React.MouseEvent) => {
                    e.stopPropagation();
                    togglePinnedRow(dataRow[OurLogKnownFieldKey.ID]);
                  }}
                  size="xs"
                  variant="transparent"
                />
              ) : null;

            const shouldRenderActions =
              (showCellActions ?? !embedded) && shouldRenderHoverElements && !isErrorRow;

            const value = dataRow[field];

            const extraMenuItems =
              field === OurLogKnownFieldKey.MESSAGE ? messageMenuItems : [];

            if (!defined(value)) {
              return (
                <LogTableBodyCell key={field} reservePinGutter={!!pin}>
                  {shouldRenderActions ? (
                    <Flex position="relative" height="100%" width="100%" justify="end">
                      {pin}
                    </Flex>
                  ) : null}
                </LogTableBodyCell>
              );
            }

            const renderedField = (
              <LogFieldRenderer
                item={getLogRowItem(field, dataRow, meta)}
                meta={meta}
                extra={{
                  ...rendererExtra,
                  canAppendTemplateToBody: true,
                  unit: meta?.units?.[field],
                }}
              />
            );

            const discoverColumn: TableColumn<keyof OurLogsResponseItem> = {
              column: {field, kind: 'field'},
              name: field,
              key: field,
              isSortable: true,
              type: meta?.fields?.[field] ?? FieldValueType.STRING,
            };

            return (
              <LogTableBodyCell
                key={field}
                data-test-id={'log-table-cell-' + field}
                reservePinGutter={!!pin}
              >
                {shouldRenderActions ? (
                  <CellAction
                    column={discoverColumn}
                    dataRow={dataRow}
                    handleCellAction={actions => {
                      switch (actions) {
                        case Actions.ADD:
                          filterOnCellValue.mutate({
                            cellValue: value,
                            field,
                            negated: false,
                          });
                          break;
                        case Actions.EXCLUDE:
                          filterOnCellValue.mutate({
                            cellValue: value,
                            field,
                            negated: true,
                          });
                          break;
                        case Actions.COPY_TO_CLIPBOARD:
                          copyCellValue.mutate({cellValue: value, field});
                          break;
                        case Actions.COPY_LINK: {
                          const logId = String(dataRow[OurLogKnownFieldKey.ID]);
                          // In frozen/embedded views (e.g. trace details) the row set is
                          // bounded, so link to the row and let it highlight + expand in
                          // context. On the standalone logs page the row may not be loaded,
                          // so filter to it instead.
                          const url = getPageUrlWithParams(location, params => {
                            if (isFrozen) {
                              params.set(LOGS_ROW_ID_KEY, logId);
                            } else {
                              params.set(LOGS_QUERY_KEY, `id:${logId}`);
                              params.delete(LOGS_ROW_ID_KEY);
                              params.delete(LOGS_ANCHOR_TIMESTAMP_KEY);
                            }
                          });
                          copy(url, {
                            successMessage: t('Copied!'),
                            errorMessage: t('Failed to copy'),
                          }).then(copied => {
                            if (copied) {
                              trackAnalytics('logs.table.row_link_copied', {
                                log_id: logId,
                                organization,
                              });
                            }
                          });
                          break;
                        }
                        default:
                          break;
                      }
                    }}
                    allowActions={ALLOWED_CELL_ACTIONS}
                    extraMenuItems={[
                      ...extraMenuItems,
                      ...scrollToLogMenuItems,
                      ...viewInContextMenuItems,
                    ]}
                    pin={pin}
                  >
                    {renderedField}
                  </CellAction>
                ) : (
                  renderedField
                )}
              </LogTableBodyCell>
            );
          })
        )}
      </LogTableRow>
      {expanded && !isErrorRow && (
        <LogRowDetails
          dataRow={dataRow}
          routingHint={routingHint}
          highlightTerms={highlightTerms}
          embedded={embedded}
          meta={meta}
          expansionKey={expansionKey}
          onExpandHeight={onExpandHeight}
        />
      )}
    </Fragment>
  );
});

function LogRowDetails({
  dataRow,
  routingHint,
  embedded,
  highlightTerms,
  meta,
  expansionKey,
  onExpandHeight,
}: {
  dataRow: OurLogsResponseItem;
  embedded: boolean;
  expansionKey: string;
  highlightTerms: string[];
  meta: EventsMetaType | undefined;
  onExpandHeight?: (logItemId: string, estimatedHeight: number) => void;
  routingHint?: string;
}) {
  const measureRef = useCallback(
    (node: HTMLTableRowElement | null) => {
      if (!node || !onExpandHeight) {
        return;
      }
      const report = () => onExpandHeight(expansionKey, node.offsetHeight);
      report();
      const observer = new ResizeObserver(report);
      observer.observe(node);
      return () => observer.disconnect();
    },
    [expansionKey, onExpandHeight]
  );
  const location = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const project = useProjectFromId({
    project_id: '' + dataRow[OurLogKnownFieldKey.PROJECT_ID],
  });
  const projectSlug = project?.slug ?? '';
  const useRawAttributeNames = organization.features.includes(
    'trace-item-details-raw-attribute-names'
  );
  const getActions = useLogAttributesTreeActions({embedded});
  const [caseInsensitivity] = useCaseInsensitivity();
  const severityNumber = dataRow[OurLogKnownFieldKey.SEVERITY_NUMBER];
  const severityText = dataRow[OurLogKnownFieldKey.SEVERITY];

  const level = getLogSeverityLevel(
    typeof severityNumber === 'number' ? severityNumber : null,
    typeof severityText === 'string' ? severityText : null
  );
  const missingLogId = !dataRow[OurLogKnownFieldKey.ID];
  const isPseudoRow = isPseudoLogResponseItem(dataRow);
  const fullLogDataResult = useExploreLogsTableRow({
    logId: String(dataRow[OurLogKnownFieldKey.ID] ?? ''),
    projectId: String(dataRow[OurLogKnownFieldKey.PROJECT_ID] ?? ''),
    traceId: String(dataRow[OurLogKnownFieldKey.TRACE_ID] ?? ''),
    timestamp: isRegularLogResponseItem(dataRow)
      ? getLogRowTimestampMillis(dataRow) / 1000
      : null,
    enabled: !missingLogId && !isPseudoRow,
    routingHint,
  });

  const {data, isPending, isError} = fullLogDataResult;
  const timestamp = dataRow[OurLogKnownFieldKey.TIMESTAMP];
  const sortedAttributes = useMemo(() => {
    if (!data) {
      return [];
    }
    const attributes = toSplicedSorted(
      data.attributes.filter(
        attribute => !HiddenLogDetailFields.includes(attribute.name)
      ),
      {name: OurLogKnownFieldKey.TIMESTAMP, type: 'str', value: timestamp},
      (a, b) => a.name.localeCompare(b.name)
    );
    return useRawAttributeNames
      ? attributes.toSorted((a, b) =>
          (a.rawName ?? a.name).localeCompare(b.rawName ?? b.name)
        )
      : attributes;
  }, [data, timestamp, useRawAttributeNames]);

  const theme = useTheme();
  const logColors = getLogColors(level, theme);
  const attributes =
    data?.attributes?.reduce<Record<string, TraceItemAttributeScalarValue>>(
      (it, attr) => {
        it[attr.name] = getScalarAttributeValue(attr);
        return it;
      },
      {[OurLogKnownFieldKey.TIMESTAMP]: dataRow[OurLogKnownFieldKey.TIMESTAMP]}
    ) ?? {};
  const attributeTypes =
    data?.attributes?.reduce<Record<string, TraceItemResponseAttribute['type']>>(
      (it, attr) => {
        it[attr.name] = attr.type;
        return it;
      },
      {}
    ) ?? {};

  if (missingLogId || isError) {
    return (
      <DetailsWrapper ref={measureRef}>
        <EmptyStreamWrapper>
          <IconWarning variant="muted" size="lg" />
        </EmptyStreamWrapper>
      </DetailsWrapper>
    );
  }

  const message = String(
    attributes[OurLogKnownFieldKey.MESSAGE] ?? dataRow[OurLogKnownFieldKey.MESSAGE] ?? ''
  );

  return (
    <DetailsWrapper ref={measureRef}>
      <LogDetailTableBodyCell>
        {isPending && <LoadingIndicator />}
        {!isPending && data && (
          <Fragment>
            <DetailsContent>
              <DetailsBody>
                {isRegularLogResponseItem(dataRow) ? (
                  <LogBodyRenderer
                    item={{
                      ...getLogRowItem(OurLogKnownFieldKey.MESSAGE, dataRow, meta),
                      value: message,
                    }}
                    extra={{
                      highlightTerms,
                      logColors,
                      wrapBody: true,
                      location,
                      navigate,
                      organization,
                      datetime: selection.datetime,
                      caseSensitiveHighlighting: !caseInsensitivity,
                      projectSlug,
                      attributes,
                      attributeTypes,
                      meta,
                      theme,
                      traceItemMeta: data?.meta,
                    }}
                  />
                ) : (
                  <span>{message}</span>
                )}
              </DetailsBody>
              <LogAttributeTreeWrapper>
                <AttributesTree<RendererExtra>
                  attributes={sortedAttributes}
                  getCustomActions={getActions}
                  getAdjustedAttributeKey={adjustAliases}
                  config={{attributeDetailsType: 'log'}}
                  renderers={LogAttributesRendererMap}
                  rendererExtra={{
                    caseSensitiveHighlighting: !caseInsensitivity,
                    datetime: selection.datetime,
                    highlightTerms,
                    logColors,
                    location,
                    navigate,
                    organization,
                    projectSlug,
                    attributes,
                    attributeTypes,
                    theme,
                    meta,
                    project,
                    traceItemMeta: data?.meta,
                    disableLazyLoad: true, // We disable lazy loading in the log details view since a user has to open it first.
                  }}
                />
              </LogAttributeTreeWrapper>
            </DetailsContent>
          </Fragment>
        )}
      </LogDetailTableBodyCell>
      {!isPending && data && (
        <LogDetailTableActionsCell
          style={{alignItems: 'center', justifyContent: 'space-between'}}
        >
          <LogRowDetailsActions
            routingHint={routingHint}
            fullLogDataResult={fullLogDataResult}
            projectSlug={projectSlug}
            tableDataRow={dataRow}
          />
        </LogDetailTableActionsCell>
      )}
    </DetailsWrapper>
  );
}

function LogRowDetailsFilterActions({filter}: {filter: MessageFilter}) {
  const addSearchFilter = useAddSearchFilter();
  return (
    <LogDetailTableActionsButtonBar>
      <Button
        variant="transparent"
        size="sm"
        icon={<IconAdd />}
        onClick={() => {
          addSearchFilter({key: filter.key, value: filter.value});
        }}
      >
        {t('Add to filter')}
      </Button>
      <Button
        variant="transparent"
        size="sm"
        icon={<IconSubtract />}
        onClick={() => {
          addSearchFilter({key: filter.key, value: filter.value, negated: true});
        }}
      >
        {t('Exclude from filter')}
      </Button>
    </LogDetailTableActionsButtonBar>
  );
}

function LogRowDetailsActions({
  fullLogDataResult,
  routingHint,
  projectSlug,
  tableDataRow,
}: {
  fullLogDataResult: UseQueryResult<TraceItemDetailsResponse>;
  projectSlug: string;
  tableDataRow: OurLogsResponseItem;
  routingHint?: string;
}) {
  const {data, isPending, isError} = fullLogDataResult;
  const isFrozen = useLogsFrozenIsFrozen();
  const organization = useOrganization();
  const user = useUser();
  const showFilterButtons = !isFrozen;
  const message = String(
    data?.attributes?.find(attr => attr.name === OurLogKnownFieldKey.MESSAGE)?.value ??
      tableDataRow[OurLogKnownFieldKey.MESSAGE] ??
      ''
  );
  const messageFilter = getMessageFilter(
    OurLogKnownFieldKey.MESSAGE,
    tableDataRow,
    message
  );

  const {copy} = useCopyToClipboard();

  const useRawAttributeNames = organization.features.includes(
    'trace-item-details-raw-attribute-names'
  );
  // Memoize in case we are attempting to copy large JSON objects.
  const json = useMemo(
    () => ourlogToJson(data, useRawAttributeNames),
    [data, useRawAttributeNames]
  );
  let logDebugEndpoint: string | undefined;

  if (user.isSuperuser && projectSlug && isRegularLogResponseItem(tableDataRow)) {
    const logId = tableDataRow[OurLogKnownFieldKey.ID] ?? '';
    const traceId = tableDataRow[OurLogKnownFieldKey.TRACE_ID] ?? '';

    if (logId && traceId) {
      const query = new URLSearchParams({
        item_type: TraceItemDataset.LOGS,
        trace_id: traceId,
        debug: 'true',
        timestamp: String(
          normalizeTimestampToSeconds(getLogRowTimestampMillis(tableDataRow))
        ),
      });

      if (routingHint) {
        query.set('routing_hint', routingHint);
      }

      logDebugEndpoint = resolveHostname(
        `/api/0${getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/trace-items/$itemId/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              projectIdOrSlug: projectSlug,
              itemId: logId,
            },
          }
        )}?${query}`
      );
    }
  }

  const betterCopyToClipboard = () => {
    if (!json) {
      return;
    }
    copy(json, {successMessage: t('Copied!'), errorMessage: t('Failed to copy')}).then(
      () => {
        trackAnalytics('logs.table.row_copied_as_json', {
          log_id: String(tableDataRow[OurLogKnownFieldKey.ID]),
          organization,
        });
      }
    );
  };

  return (
    <Fragment>
      {showFilterButtons ? (
        <LogRowDetailsFilterActions filter={messageFilter} />
      ) : (
        <span />
      )}
      <LogDetailTableActionsButtonBar>
        <Button
          variant="transparent"
          size="sm"
          icon={<IconJson />}
          onClick={betterCopyToClipboard}
          disabled={isPending || isError || !json}
        >
          {t('Copy as JSON')}
        </Button>
        {logDebugEndpoint ? (
          <LinkButton
            variant="transparent"
            size="sm"
            href={logDebugEndpoint}
            icon={<IconTerminal />}
          >
            {t('Debug JSON')}
          </LinkButton>
        ) : null}
      </LogDetailTableActionsButtonBar>
    </Fragment>
  );
}
