import {useMemo, useState} from 'react';
import {useLocation} from 'react-router';

import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {openModal} from '@sentry/scraps/modal';

import {ChartLayersControl} from 'sentry/components/charts/chartLayersControl';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';
import {widgetViewerModalCss} from 'sentry/views/dashboards/modals/widgetViewerModal/styles';
import {DisplayType, type Widget, WidgetType} from 'sentry/views/dashboards/types';
import type {WidgetTimeSeries} from 'sentry/views/dashboards/utils/transformTimeSeriesResponse';
import {useTimeRangeWarning} from 'sentry/views/dashboards/widgetCard';
import {BreakdownTotal} from 'sentry/views/dashboards/widgetCard/breakdownTotal';
import {useWidgetChartLayers} from 'sentry/views/dashboards/widgetCard/useWidgetChartLayers';
import {VisualizationWidget} from 'sentry/views/dashboards/widgetCard/visualizationWidget';
import {
  getMenuOptions,
  withMenuActionCallback,
} from 'sentry/views/dashboards/widgetCard/widgetCardContextMenu';
import {WidgetFrame} from 'sentry/views/dashboards/widgetCard/widgetFrame';
import {readableConditions} from 'sentry/views/dashboards/widgetCard/widgetLLMContext';
import {Referrer} from 'sentry/views/explore/conversations/utils/referrers';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {useAgentFilter} from 'sentry/views/insights/pages/agents/hooks/useAgentFilter';
import {
  getAgentRunsFilter,
  getAiClientSpansFilter,
  getToolSpansFilter,
} from 'sentry/views/insights/pages/agents/utils/query';
import {SpanFields} from 'sentry/views/insights/types';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {AgentsChartModal} from './agentsChartModal';
import {AgentsChartsBanner} from './agentsChartsBanner';
import {useAgentsChartsState} from './agentsChartsControls';

// Matches the default dashboard chart widget: two 120px rows and a 16px gap.
const CHART_HEIGHT = '256px';

const COUNT = `count(${SpanFields.SPAN_DURATION})` as const;
const COST = `sum(${SpanFields.GEN_AI_COST_TOTAL_TOKENS})` as const;

function createGroupedWidget({
  id,
  title,
  description,
  query,
  groupBy,
  aggregate,
  interval,
  groupByLabel,
  aggregateLabel,
}: {
  aggregate: string;
  aggregateLabel: string;
  description: string;
  groupBy: string;
  groupByLabel: string;
  id: string;
  interval: string;
  query: string;
  title: string;
}): Widget {
  return {
    id,
    title,
    description,
    displayType: DisplayType.BAR,
    widgetType: WidgetType.SPANS,
    interval,
    limit: 3,
    queries: [
      {
        name: '',
        conditions: query,
        fields: [groupBy, aggregate],
        aggregates: [aggregate],
        columns: [groupBy],
        fieldAliases: [groupByLabel, aggregateLabel],
        orderby: `-${aggregate}`,
      },
    ],
  };
}

export function AgentsCharts() {
  const agentsChartsState = useAgentsChartsState();
  const {
    chartInterval,
    hasNoAgentOrToolData,
    isChartDataPending,
    showMissingAgentDataBanner,
  } = agentsChartsState;
  const {agentQuery} = useAgentFilter();
  const agentFilterSuffix = agentQuery ? ` ${agentQuery}` : '';

  const agentRunsQuery = `${getAgentRunsFilter()}${agentFilterSuffix}`;
  const estimatedCostQuery = `${getAiClientSpansFilter()}${agentFilterSuffix}`;
  const toolCallsQuery = `${getToolSpansFilter()}${agentFilterSuffix}`;

  const widgets = useMemo<Widget[]>(() => {
    const estimatedCostWidget = createGroupedWidget({
      id: 'explore-agents-estimated-cost',
      interval: chartInterval,
      title: t('Estimated Cost'),
      description: t('Estimated cost of LLM calls grouped by response model.'),
      query: estimatedCostQuery,
      groupBy: SpanFields.GEN_AI_RESPONSE_MODEL,
      aggregate: COST,
      groupByLabel: t('Model'),
      aggregateLabel: t('Estimated Cost'),
    });

    if (hasNoAgentOrToolData) {
      return [estimatedCostWidget];
    }

    return [
      estimatedCostWidget,
      createGroupedWidget({
        id: 'explore-agents-agent-runs',
        interval: chartInterval,
        title: t('Agent Runs'),
        description: t('Number of agent runs grouped by agent name.'),
        query: agentRunsQuery,
        groupBy: SpanFields.GEN_AI_AGENT_NAME,
        aggregate: COUNT,
        groupByLabel: t('Agent Name'),
        aggregateLabel: t('Runs'),
      }),
      createGroupedWidget({
        id: 'explore-agents-tool-calls',
        interval: chartInterval,
        title: t('Tool Calls'),
        description: t('Number of tool calls grouped by tool name.'),
        query: toolCallsQuery,
        groupBy: SpanFields.GEN_AI_TOOL_NAME,
        aggregate: COUNT,
        groupByLabel: t('Tool Name'),
        aggregateLabel: t('Calls'),
      }),
    ];
  }, [
    agentRunsQuery,
    chartInterval,
    estimatedCostQuery,
    hasNoAgentOrToolData,
    toolCallsQuery,
  ]);

  return (
    <Container containerType="inline-size">
      <Stack gap="sm">
        <AgentsChartsBanner show={showMissingAgentDataBanner} />
        {isChartDataPending ? (
          <Flex align="center" justify="center" minHeight={CHART_HEIGHT}>
            <LoadingIndicator />
          </Flex>
        ) : (
          <Grid
            columns={
              hasNoAgentOrToolData
                ? 'minmax(0, 1fr)'
                : {zero: 'minmax(0, 1fr)', xl: 'repeat(3, minmax(0, 1fr))'}
            }
            gap="md"
          >
            {widgets.map(widget => (
              <Container key={widget.id} height={CHART_HEIGHT} minWidth="0">
                <ErrorBoundary mini>
                  <AgentsChart widget={widget} />
                </ErrorBoundary>
              </Container>
            ))}
          </Grid>
        )}
      </Stack>
    </Container>
  );
}

const AgentsChart = registerLLMContext('widget', AgentsChartContent);

function AgentsChartContent({widget}: {widget: Widget}) {
  const organization = useOrganization();
  const location = useLocation();
  const {selection} = usePageFilters();
  const [timeseriesResults, setTimeseriesResults] = useState<WidgetTimeSeries[]>();
  const chartLayers = useWidgetChartLayers({
    widget,
    interval: widget.interval,
    hidden: true,
  });
  const timeRangeWarning = useTimeRangeWarning({widget});

  const llmContext = {
    title: widget.title,
    displayType: widget.displayType,
    widgetType: widget.widgetType,
    queries: widget.queries.map(query => ({
      ...query,
      conditions: readableConditions(query.conditions),
    })),
  };
  useLLMContext(llmContext);
  const {openChatPrompt} = useSeerExplorerContext();
  const canAskSeer =
    organization.features.includes('seer-explorer-chat-prompts') &&
    isSeerExplorerEnabled(organization);

  const menuOptions = getMenuOptions(
    undefined,
    organization,
    selection,
    {...widget, legendType: 'breakdown'},
    false,
    undefined,
    undefined,
    location,
    undefined,
    undefined,
    undefined,
    timeseriesResults,
    canAskSeer
      ? () =>
          openChatPrompt({
            prompt: t('What would you like to know about the "%s" chart?', widget.title),
            context: llmContext,
            referrer: 'ask_seer.conversations_chart',
          })
      : undefined
  );
  const actions = withMenuActionCallback(menuOptions, key => {
    const saveType = getSaveType(key);
    if (saveType && widget.id) {
      trackAnalytics('conversations.save_as', {
        organization,
        chart: widget.id,
        save_type: saveType,
      });
    }
  });

  const {conditions, aggregates} = widget.queries[0]!;
  const aggregate = aggregates[0] as typeof COUNT | typeof COST;
  const {data: totals} = useSpans(
    {search: conditions, fields: [aggregate]},
    Referrer.CHART
  );
  const total = totals[0]?.[aggregate];
  const meta = timeseriesResults?.[0]?.timeSeries.meta;

  return (
    <WidgetFrame
      title={widget.title}
      description={widget.description}
      actions={actions}
      warnings={timeRangeWarning ? [timeRangeWarning] : undefined}
      headerActions={
        chartLayers.layerControl && (
          <ChartLayersControl triggerLabel="icon" {...chartLayers.layerControl} />
        )
      }
      noVisualizationPadding
      titleSummary={
        total !== undefined && meta ? (
          <BreakdownTotal
            aggregate={aggregate}
            meta={meta}
            selection={selection}
            value={total}
          />
        ) : undefined
      }
      onFullScreenViewClick={() =>
        openModal(modalProps => <AgentsChartModal {...modalProps} widget={widget} />, {
          modalCss: widgetViewerModalCss,
        })
      }
    >
      <VisualizationWidget
        widget={widget}
        selection={selection}
        widgetInterval={widget.interval}
        showLegend="never"
        showReleases={chartLayers.showReleases}
        showConfidence={chartLayers.showConfidence}
        onDataFetched={results => setTimeseriesResults(results.timeseriesResults)}
      />
    </WidgetFrame>
  );
}

function getSaveType(menuKey: string): 'alert' | 'dashboard' | null {
  if (menuKey === 'add-to-dashboard') {
    return 'dashboard';
  }
  if (menuKey.startsWith('create-alert')) {
    return 'alert';
  }
  return null;
}
