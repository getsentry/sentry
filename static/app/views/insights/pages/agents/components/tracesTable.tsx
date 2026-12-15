import {memo, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';
import {keepPreviousData, useQuery} from '@tanstack/react-query';
import {parseAsArrayOf, parseAsString, useQueryStates} from 'nuqs';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {COL_WIDTH_UNDEFINED} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';
import {isOverflown} from '@sentry/scraps/useHoverOverlay';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {modifyFilterValue} from 'sentry/components/searchQueryBuilder/hooks/useQueryBuilderState';
import {
  escapeTagValueForSearch,
  getFilterValueType,
} from 'sentry/components/searchQueryBuilder/tokens/filter/utils';
import {
  getInitialInputValue,
  getSelectedValuesFromText,
  prepareInputValueForSaving,
} from 'sentry/components/searchQueryBuilder/tokens/filter/valueCombobox';
import {
  DataGrid,
  type GridColumnHeader,
  type GridColumnOrder,
} from 'sentry/components/tables/dataGrid';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {FieldKind} from 'sentry/utils/fields';
import {getPaginationProps} from 'sentry/utils/pagination';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  getFieldDefinitionForDataset,
  getFilterToken,
} from 'sentry/views/dashboards/globalFilter/utils';
import {
  DashboardFilterKeys,
  WidgetType,
  type DashboardFilters,
  type GlobalFilter,
} from 'sentry/views/dashboards/types';
import {
  applyDashboardFilters,
  getDashboardFiltersFromURL,
} from 'sentry/views/dashboards/utils';
import {FRAMELESS_STYLES} from 'sentry/views/dashboards/widgets/tableWidget/tableWidgetVisualization';
import {SAMPLING_MODE} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {useTracesApiOptions} from 'sentry/views/explore/hooks/useTraces';
import {getExploreUrl} from 'sentry/views/explore/utils';
import {CurrencyCell} from 'sentry/views/insights/common/components/tableCells/currencyCell';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';
import {useTableCursor} from 'sentry/views/insights/pages/agents/hooks/useTableCursor';
import {resolveAgentName} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import {
  ErrorCell,
  NumberPlaceholder,
} from 'sentry/views/insights/pages/agents/utils/cells';
import {
  getAgentRunsFilter,
  getAiClientSpansFilter,
  getHasAgentNameFilter,
  getHasAiSpansFilter,
  getToolSpansFilter,
} from 'sentry/views/insights/pages/agents/utils/query';
import {Referrer} from 'sentry/views/insights/pages/agents/utils/referrers';
import {
  FilterUrlParams,
  TableUrlParams,
} from 'sentry/views/insights/pages/agents/utils/urlParams';
import {DurationCell} from 'sentry/views/insights/pages/platform/shared/table/DurationCell';
import {NumberCell} from 'sentry/views/insights/pages/platform/shared/table/NumberCell';
import {SpanFields} from 'sentry/views/insights/types';
import {TraceViewSources} from 'sentry/views/performance/traceDetails/traceHeader/traceViewSources';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';
import {TraceLayoutTabKeys} from 'sentry/views/performance/traceDetails/useTraceLayoutTabs';

interface TableData {
  agents: string[];
  duration: number;
  errors: number;
  llmCalls: number;
  timestamp: number;
  toolCalls: number;
  totalCost: number | null;
  totalTokens: number;
  traceId: string;
  transaction: string;
  isAgentDataLoading?: boolean;
  isSpanDataLoading?: boolean;
}

const defaultColumnOrder: Array<GridColumnOrder<string>> = [
  {key: 'traceId', name: t('Trace ID'), width: 110},
  {key: 'agents', name: t('Agents / Trace Root'), width: COL_WIDTH_UNDEFINED},
  {key: 'duration', name: t('Root Duration'), width: 130},
  {key: 'errors', name: t('Errors'), width: 100},
  {key: 'llmCalls', name: t('LLM Calls'), width: 110},
  {key: 'toolCalls', name: t('Tool Calls'), width: 110},
  {key: 'totalTokens', name: t('Total Tokens'), width: 120},
  {key: 'totalCost', name: t('Total Cost'), width: 120},
  {key: 'age', name: t('Age'), width: 110},
];

const rightAlignColumns = new Set([
  'duration',
  'errors',
  'llmCalls',
  'totalTokens',
  'toolCalls',
  'totalCost',
  'age',
]);

const DEFAULT_LIMIT = 10;
const LLM_CALLS_FIELD = `count_if(\`${getAiClientSpansFilter()}\`)` as const;
const TOOL_CALLS_FIELD = `count_if(\`${getToolSpansFilter()}\`)` as const;

type AgentFilterMode = 'dashboard-global' | 'page-agent';

interface TracesTableProps {
  agentFilterMode: AgentFilterMode;
  dashboardFilters?: DashboardFilters;
  frameless?: boolean;
  limit?: number;
  tableWidths?: number[];
}

export function TracesTable({
  agentFilterMode,
  frameless,
  dashboardFilters,
  limit = DEFAULT_LIMIT,
  tableWidths,
}: TracesTableProps) {
  const columnOrder = useMemo(
    () =>
      tableWidths?.length === defaultColumnOrder.length
        ? defaultColumnOrder.map((column, index) => ({
            ...column,
            width: tableWidths[index],
          }))
        : defaultColumnOrder,
    [tableWidths]
  );

  const combinedQuery =
    applyDashboardFilters({
      baseQuery: useCombinedQuery(getHasAiSpansFilter()),
      dashboardFilters,
      // This widget technically has its own widget type, but it uses the spans dataset
      widgetType: WidgetType.SPANS,
    }) ?? '';

  const {cursor, setCursor} = useTableCursor();

  const tracesRequest = useQuery({
    ...useTracesApiOptions({query: combinedQuery, sort: '-timestamp', cursor, limit}),
    select: selectJsonWithHeaders,
    placeholderData: keepPreviousData,
  });

  const pageLinks = tracesRequest?.data?.headers.Link;
  const tracesData = tracesRequest.data?.json?.data;
  const hasTraces = Boolean(tracesData?.length);

  const spansRequest = useSpans(
    {
      // Exclude agent runs as they include aggregated data which would lead to double counting e.g. token usage
      search: `${getAgentRunsFilter({negated: true})} trace:[${tracesData?.map(span => span.trace).join(',')}]`,
      fields: [
        'trace',
        LLM_CALLS_FIELD,
        TOOL_CALLS_FIELD,
        'sum(gen_ai.usage.total_tokens)',
        'sum(gen_ai.cost.total_tokens)',
      ],
      limit: tracesData?.length ?? 0,
      enabled: hasTraces,
      samplingMode: SAMPLING_MODE.HIGH_ACCURACY,
      extrapolationMode: 'none',
    },
    Referrer.TRACES_TABLE
  );

  const agentsRequest = useSpans(
    {
      search: `${getAgentRunsFilter()} ${getHasAgentNameFilter()} trace:[${tracesData?.map(span => `"${span.trace}"`).join(',')}]`,
      fields: ['trace', 'gen_ai.agent.name', 'gen_ai.function_id', 'timestamp'],
      sorts: [{field: 'timestamp', kind: 'asc'}],
      samplingMode: SAMPLING_MODE.HIGH_ACCURACY,
      enabled: hasTraces,
    },
    Referrer.TRACES_TABLE
  );

  const traceAgents = useMemo<Map<string, Set<string>>>(() => {
    if (!agentsRequest.data) {
      return new Map();
    }
    return agentsRequest.data.reduce((acc, span) => {
      const agentName = resolveAgentName(span);
      if (agentName) {
        const agentsSet = acc.get(span.trace) ?? new Set();
        agentsSet.add(agentName);
        acc.set(span.trace, agentsSet);
      }
      return acc;
    }, new Map<string, Set<string>>());
  }, [agentsRequest.data]);

  const traceErrorRequest = useSpans(
    {
      search: `span.status:[internal_error,error] trace:[${tracesData?.map(span => `"${span.trace}"`).join(',')}] has:gen_ai.operation.name`,
      fields: ['trace', 'count(span.duration)'],
      limit: tracesData?.length ?? 0,
      enabled: hasTraces,
      samplingMode: SAMPLING_MODE.HIGH_ACCURACY,
      extrapolationMode: 'none',
    },
    Referrer.TRACES_TABLE
  );

  const spanDataMap = useMemo(() => {
    if (!spansRequest.data || !traceErrorRequest.data) {
      return {};
    }
    // sum up the error spans for a trace
    const errors = traceErrorRequest.data?.reduce<Record<string, number>>((acc, span) => {
      acc[span.trace] = Number(span['count(span.duration)'] ?? 0);
      return acc;
    }, {});

    return spansRequest.data.reduce<
      Record<
        string,
        {
          llmCalls: number;
          toolCalls: number;
          totalCost: number | null;
          totalErrors: number;
          totalTokens: number;
        }
      >
    >((acc, span) => {
      // The sum is null when no span in the trace has a cost (e.g. a model with no known
      // price). Keep it null so the cell shows "—" instead of a $0.00 that reads as free.
      const totalCost = span['sum(gen_ai.cost.total_tokens)'];
      acc[span.trace] = {
        llmCalls: Number(span[LLM_CALLS_FIELD] ?? 0),
        toolCalls: Number(span[TOOL_CALLS_FIELD] ?? 0),
        totalTokens: Number(span['sum(gen_ai.usage.total_tokens)'] ?? 0),
        totalCost: defined(totalCost) ? Number(totalCost) : null,
        totalErrors: Number(errors[span.trace] ?? 0),
      };
      return acc;
    }, {});
  }, [spansRequest.data, traceErrorRequest.data]);

  const tableData = useMemo(() => {
    if (!tracesData) {
      return [];
    }

    return tracesData.map(span => ({
      traceId: span.trace,
      transaction: span.name ?? '',
      duration: span.duration,
      errors: spanDataMap[span.trace]?.totalErrors ?? 0,
      llmCalls: spanDataMap[span.trace]?.llmCalls ?? 0,
      toolCalls: spanDataMap[span.trace]?.toolCalls ?? 0,
      totalTokens: spanDataMap[span.trace]?.totalTokens ?? 0,
      totalCost: spanDataMap[span.trace]?.totalCost ?? null,
      timestamp: span.start,
      agents: Array.from(traceAgents.get(span.trace) ?? []),
      isAgentDataLoading: agentsRequest.isLoading,
      isSpanDataLoading: spansRequest.isLoading || traceErrorRequest.isLoading,
    }));
  }, [
    tracesData,
    spanDataMap,
    spansRequest.isLoading,
    traceErrorRequest.isLoading,
    traceAgents,
    agentsRequest.isLoading,
  ]);

  const renderHeadCell = useCallback((column: GridColumnHeader<string>) => {
    return (
      <HeadCell align={rightAlignColumns.has(column.key) ? 'right' : 'left'}>
        {column.name}
        {column.key === 'age' && <IconArrow direction="down" size="xs" />}
        {column.key === 'agents' && <Container width="100vw" />}
      </HeadCell>
    );
  }, []);

  const renderBodyCell = useCallback(
    (column: GridColumnOrder<string>, dataRow: TableData) => {
      return (
        <BodyCell
          agentFilterMode={agentFilterMode}
          column={column}
          dataRow={dataRow}
          query={combinedQuery}
        />
      );
    },
    [agentFilterMode, combinedQuery]
  );

  const additionalGridProps = frameless
    ? {bodyStyle: FRAMELESS_STYLES, resizable: true, height: '100%' as const}
    : {};

  const tableComponent = (
    <DataGrid
      isLoading={tracesRequest.isPending}
      error={tracesRequest.error}
      data={tableData}
      emptyMessage={<TableNoDataPanel />}
      stickyHeader
      columnOrder={columnOrder}
      grid={{renderBodyCell, renderHeadCell}}
      {...additionalGridProps}
    />
  );

  if (frameless) {
    return <FramelessContainer>{tableComponent}</FramelessContainer>;
  }
  return (
    <Container>
      <Container position="relative">
        {tableComponent}
        {tracesRequest.isPlaceholderData && <LoadingOverlay />}
      </Container>
      <StyledPagination {...getPaginationProps(pageLinks)} onCursor={setCursor} />
    </Container>
  );
}

const BodyCell = memo(function BodyCellImpl({
  agentFilterMode,
  column,
  dataRow,
  query,
}: {
  agentFilterMode: AgentFilterMode;
  column: GridColumnHeader<string>;
  dataRow: TableData;
  query: string;
}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const location = useLocation();

  switch (column.key) {
    case 'traceId': {
      const traceUrl = getTraceDetailsUrl({
        organization,
        traceSlug: dataRow.traceId,
        dateSelection: normalizeDateTimeParams(selection.datetime),
        timestamp: dataRow.timestamp / 1000,
        location: {
          ...location,
          query: {
            project: selection.projects.map(String),
            environment: selection.environments,
          },
        },
        source: TraceViewSources.AGENT_MONITORING,
        tab: TraceLayoutTabKeys.AI_SPANS,
      });
      return <Link to={traceUrl}>{dataRow.traceId.slice(0, 8)}</Link>;
    }
    case 'agents':
      if (dataRow.isAgentDataLoading) {
        return <Placeholder width="100%" height="16px" />;
      }
      return dataRow.agents.length > 0 ? (
        <AgentTags agents={dataRow.agents} filterMode={agentFilterMode} />
      ) : (
        <Container paddingLeft="xs">
          <InfoText title={dataRow.transaction} maxWidth={500} mode="overflowOnly">
            {dataRow.transaction}
          </InfoText>
        </Container>
      );
    case 'duration':
      return <DurationCell milliseconds={dataRow.duration} />;
    case 'errors':
      return (
        <Flex justify="end" width="100%">
          <ErrorCell
            value={dataRow.errors}
            target={getExploreUrl({
              query: `${query} span.status:[internal_error,error] trace:[${dataRow.traceId}]`,
              organization,
              selection,
              referrer: Referrer.TRACES_TABLE,
            })}
            isLoading={dataRow.isSpanDataLoading}
          />
        </Flex>
      );
    case 'llmCalls':
    case 'toolCalls':
    case 'totalTokens':
      if (dataRow.isSpanDataLoading) {
        return <NumberPlaceholder />;
      }
      return <NumberCell value={dataRow[column.key]} />;
    case 'totalCost':
      if (dataRow.isSpanDataLoading) {
        return <NumberPlaceholder />;
      }
      return <CurrencyCell value={dataRow.totalCost} />;
    case 'age':
      return (
        <Text align="right" variant="muted">
          <TimeSince unitStyle="short" date={new Date(dataRow.timestamp)} />
        </Text>
      );
    default:
      return null;
  }
});

function AgentTags({
  agents,
  filterMode,
}: {
  agents: string[];
  filterMode: AgentFilterMode;
}) {
  const [showAll, setShowAll] = useState(false);
  const location = useLocation();
  const [{agent: urlAgents}, setPageFilterQueryStates] = useQueryStates(
    {
      [FilterUrlParams.AGENT]: parseAsArrayOf(parseAsString),
      [TableUrlParams.CURSOR]: parseAsString,
      [DashboardFilterKeys.GLOBAL_FILTER]: parseAsStringArray,
    },
    {history: 'replace'}
  );
  const parsedGlobalFilters =
    filterMode === 'dashboard-global'
      ? (getDashboardFiltersFromURL(location)?.globalFilter ?? [])
      : [];
  const pageAgentFilterValues = filterMode === 'page-agent' ? (urlAgents ?? []) : [];

  const [showToggle, setShowToggle] = useState(false);
  const resizeObserverRef = useRef<ResizeObserver | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const agentGlobalFilter = parsedGlobalFilters.find(
    filter =>
      filter.dataset === WidgetType.SPANS &&
      filter.tag.key === SpanFields.GEN_AI_AGENT_NAME
  );

  // This logic is borrowed from the global filter selector to account for
  // array filter values.
  let dashboardAgentFilterValues: string[] = [];
  if (agentGlobalFilter) {
    const fieldDefinition = getFieldDefinitionForDataset(
      agentGlobalFilter.tag,
      agentGlobalFilter.dataset
    );
    const filterToken = getFilterToken(agentGlobalFilter, fieldDefinition);
    if (filterToken) {
      const filterValueString = agentGlobalFilter.value
        ? getInitialInputValue(filterToken, true)
        : '';
      dashboardAgentFilterValues = getSelectedValuesFromText(filterValueString).map(
        item => item.value
      );
    }
  }
  const agentFilterValues =
    filterMode === 'page-agent' ? pageAgentFilterValues : dashboardAgentFilterValues;

  // this logic is borrowed from the global filter selector
  // to correctly build array filter values and escape characters
  const buildGlobalFilterValue = (filter: GlobalFilter, newValues: string[]): string => {
    if (newValues.length === 0) {
      return '';
    }
    const fieldDefinition = getFieldDefinitionForDataset(filter.tag, filter.dataset);
    const filterToken = getFilterToken(filter, fieldDefinition);
    if (!filterToken) {
      return '';
    }
    const cleanedValue = prepareInputValueForSaving(
      getFilterValueType(filterToken, fieldDefinition),
      newValues.map(v => escapeTagValueForSearch(v, {allowArrayValue: false})).join(',')
    );
    return modifyFilterValue(filterToken.text, filterToken, cleanedValue);
  };

  const handleAgentClick = (agent: string) => {
    const isAgentInUrl = agentFilterValues.includes(agent);
    const newAgentFilterValues = isAgentInUrl
      ? agentFilterValues.filter(value => value !== agent)
      : [...agentFilterValues, agent];

    if (filterMode === 'page-agent') {
      setPageFilterQueryStates({
        [FilterUrlParams.AGENT]:
          newAgentFilterValues.length > 0 ? newAgentFilterValues : null,
        [TableUrlParams.CURSOR]: null,
      });
      return;
    }

    let newFilters: GlobalFilter[];

    // if agent global filter exists, update the filter value
    // to either add or remove the selected agent from the filter
    if (agentGlobalFilter) {
      newFilters = parsedGlobalFilters.map(filter => {
        if (
          filter.dataset === WidgetType.SPANS &&
          filter.tag.key === SpanFields.GEN_AI_AGENT_NAME
        ) {
          return {...filter, value: buildGlobalFilterValue(filter, newAgentFilterValues)};
        }
        return filter;
      });
    } else {
      const newFilter: GlobalFilter = {
        dataset: WidgetType.SPANS,
        tag: {
          key: SpanFields.GEN_AI_AGENT_NAME,
          name: SpanFields.GEN_AI_AGENT_NAME,
          kind: FieldKind.TAG,
        },
        value: '',
      };
      newFilters = [
        ...parsedGlobalFilters,
        {...newFilter, value: buildGlobalFilterValue(newFilter, [agent])},
      ];
    }

    setPageFilterQueryStates(
      {
        [DashboardFilterKeys.GLOBAL_FILTER]: newFilters.map(filter =>
          JSON.stringify(filter)
        ),
        [TableUrlParams.CURSOR]: null,
      },
      {history: 'push'}
    );
  };

  const handleShowAll = () => {
    setShowAll(!showAll);

    if (!containerRef.current) {
      return;
    }
    // While the all tags are visible, observe the container to see if it displays more than one line (22px)
    // so we can reset the show all state accordingly
    const observer = new ResizeObserver(entries => {
      const containerElement = entries[0]?.target;
      if (!containerElement || containerElement.clientHeight > 22) {
        return;
      }
      setShowToggle(false);
      setShowAll(false);
      resizeObserverRef.current?.disconnect();
      resizeObserverRef.current = null;
    });
    resizeObserverRef.current = observer;
    observer.observe(containerRef.current);
  };

  // Cleanup the resize observer when the component unmounts
  useEffect(() => {
    return () => {
      resizeObserverRef.current?.disconnect();
      resizeObserverRef.current = null;
    };
  }, []);

  return (
    <Flex
      align="start"
      direction="row"
      gap="sm"
      wrap={showAll ? 'wrap' : 'nowrap'}
      overflow="hidden"
      position="relative"
      ref={containerRef}
      onMouseEnter={event => {
        setShowToggle(isOverflown(event.currentTarget));
      }}
      onMouseLeave={() => setShowToggle(false)}
    >
      {agents.map(agent => {
        const isAgentInUrl = agentFilterValues.includes(agent);
        return (
          <Tooltip
            key={agent}
            title={isAgentInUrl ? t('Remove from filter') : t('Add to filter')}
            maxWidth={500}
            skipWrapper
          >
            <Tag key={agent} variant="muted" onClick={() => handleAgentClick(agent)}>
              {agent}
            </Tag>
          </Tooltip>
        );
      })}
      {/* Placeholder for floating button */}
      <Container width="100px" height="20px" flexShrink={0} />
      <Container
        display={showToggle || showAll ? 'block' : 'none'}
        position="absolute"
        background="primary"
        padding="2xs xs 0 xl"
        style={{bottom: '0', right: '0'}}
      >
        <Button variant="link" size="xs" onClick={handleShowAll}>
          {showAll ? t('Show less') : t('Show all')}
        </Button>
      </Container>
    </Flex>
  );
}

const FramelessContainer = styled('div')`
  height: 100%;

  tbody {
    align-content: start;
  }
`;

const LoadingOverlay = styled('div')`
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background-color: ${p => p.theme.tokens.background.primary};
  opacity: 0.5;
  z-index: 1;
`;

/**
 * Used to force the cell to expand take as much width as possible in the table layout
 * otherwise grid editable will let the last column grow
 */
const HeadCell = styled('div')<{align: 'left' | 'right'}>`
  display: flex;
  flex: 1;
  align-items: center;
  gap: ${p => p.theme.space.xs};
  justify-content: ${p => (p.align === 'right' ? 'flex-end' : 'flex-start')};
`;

const StyledPagination = styled(Pagination)`
  margin-top: 0;
`;
