import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';
import {TelemetryClassifierFixture} from 'sentry-fixture/telemetryClassifier';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {GlobalModal} from '@sentry/scraps/modal';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {trackAnalytics} from 'sentry/utils/analytics';
import {AI_AGENTS_GETTING_STARTED_DOCS_LINK} from 'sentry/views/insights/pages/agents/utils/docsLinks';

import {Referrer} from './utils/referrers';
import ConversationsOverviewPage from './overview';

jest.mock('sentry/utils/analytics');

const organization = OrganizationFixture();

const MISSING_AGENT_SPANS_MESSAGE =
  'You’re sending LLM calls only — no agent or tool spans yet. Running agents in your app?';
const AGENT_OR_TOOL_QUERY = '(gen_ai.operation.type:agent OR gen_ai.operation.type:tool)';
const LLM_QUERY = 'gen_ai.operation.type:ai_client';

describe('ConversationsOverviewPage', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', hasInsightsAgentMonitoring: true}),
    ]);
    localStorage.setItem(
      `conversations:projects-with-data:${organization.slug}`,
      JSON.stringify([-1])
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({referrer: Referrer.CHART})],
      body: {data: [{id: 'agent-span-id'}]},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-timeseries/`,
      body: {
        timeSeries: [
          TimeSeriesFixture({
            yAxis: 'count_unique(gen_ai.conversation.id)',
            meta: {valueType: 'number', valueUnit: null, interval: 1_800_000},
          }),
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {meta: {isMetricsData: false}},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/stats/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/traces/`,
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      body: {
        dataset: [],
        environment: [],
        field: [],
        orderby: [],
        projects: [],
        query: {error: null, fields: [], valid: true},
        valid: true,
      },
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project-slug/keys/`,
      body: ProjectKeysFixture(),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdks/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-updates/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'POST',
      body: {},
    });
  });

  afterEach(() => {
    localStorage.clear();
    MockApiClient.clearMockResponses();
  });

  it('defaults to conversations when conversation data is known', async () => {
    render(<ConversationsOverviewPage />, {organization});

    expect(await screen.findByRole('tab', {name: 'Conversations'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    const agentRunsChartTitle = await screen.findByText('Agent Runs');
    const estimatedCostChartTitle = screen.getByText('Estimated Cost');
    expect(screen.getByText('Tool Calls')).toBeInTheDocument();
    expect(
      estimatedCostChartTitle.compareDocumentPosition(agentRunsChartTitle) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();

    const chartInterval = screen.getByRole('button', {name: /^Chart interval:/});
    const tabList = screen.getByRole('tablist');
    const tableSearch = screen.getByRole('combobox', {name: 'Add a search term'});
    expect(
      chartInterval.compareDocumentPosition(tabList) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(
      tabList.compareDocumentPosition(tableSearch) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it('only fetches conversations on the Conversations tab', async () => {
    const conversationsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [],
    });
    render(<ConversationsOverviewPage />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/agents/`,
          query: {table: 'traces'},
        },
      },
    });

    expect(
      await screen.findByPlaceholderText(
        'Search by trace ID, operation, service, or user'
      )
    ).toBeInTheDocument();
    expect(conversationsRequest).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('tab', {name: 'LLM Calls'}));
    expect(
      await screen.findByRole('row', {name: 'has:gen_ai.output.messages'})
    ).toBeInTheDocument();
    expect(conversationsRequest).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('tab', {name: 'Conversations'}));
    await waitFor(() => expect(conversationsRequest).toHaveBeenCalledTimes(1));

    await userEvent.click(screen.getByRole('tab', {name: 'Traces'}));
    await userEvent.click(screen.getByRole('tab', {name: 'LLM Calls'}));
    expect(conversationsRequest).toHaveBeenCalledTimes(1);
  });

  it('lets people remove the pre-filled LLM Calls filter', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    const spansRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
      match: [
        MockApiClient.matchQuery({
          query: LLM_QUERY,
          referrer: 'api.explore.spans-samples-table',
        }),
      ],
    });
    render(<ConversationsOverviewPage />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/agents/`,
          query: {table: 'spans'},
        },
      },
    });

    await userEvent.click(
      await screen.findByRole('button', {name: 'Remove filter: has'})
    );
    await waitFor(() => expect(spansRequest).toHaveBeenCalled());
  });

  it('keeps the pre-filled LLM Calls filter after switching tabs', async () => {
    render(<ConversationsOverviewPage />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/agents/`,
          query: {table: 'spans'},
        },
      },
    });

    expect(
      await screen.findByRole('row', {name: 'has:gen_ai.output.messages'})
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', {name: 'Traces'}));
    await userEvent.click(screen.getByRole('tab', {name: 'LLM Calls'}));
    expect(
      await screen.findByRole('row', {name: 'has:gen_ai.output.messages'})
    ).toBeInTheDocument();
  });

  it('filters conversations to those with errors', async () => {
    const allRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [],
      match: [MockApiClient.matchQuery({query: ''})],
    });
    const errorsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [],
      match: [MockApiClient.matchQuery({query: 'conversation.errors:>0'})],
    });
    const {router} = render(<ConversationsOverviewPage />, {organization});

    const toggle = await screen.findByRole('checkbox', {name: 'Errors only'});
    expect(toggle).not.toBeChecked();
    await waitFor(() => expect(allRequest).toHaveBeenCalledTimes(1));
    expect(errorsRequest).not.toHaveBeenCalled();

    await userEvent.click(toggle);
    await waitFor(() => expect(errorsRequest).toHaveBeenCalledTimes(1));
    expect(router.location.query.errorsOnly).toBe('true');

    await waitFor(() =>
      expect(screen.getByRole('checkbox', {name: 'Errors only'})).toBeChecked()
    );
    await userEvent.click(screen.getByRole('checkbox', {name: 'Errors only'}));
    await waitFor(() => expect(router.location.query.errorsOnly).toBeUndefined());

    // Toggling back and forth within the cache window reuses earlier responses.
    await userEvent.click(screen.getByRole('checkbox', {name: 'Errors only'}));
    await waitFor(() => expect(router.location.query.errorsOnly).toBe('true'));
    expect(allRequest).toHaveBeenCalledTimes(1);
    expect(errorsRequest).toHaveBeenCalledTimes(1);
  });

  it('hides the errors toggle outside the Conversations tab', async () => {
    render(<ConversationsOverviewPage />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/agents/`,
          query: {table: 'traces'},
        },
      },
    });

    expect(
      await screen.findByPlaceholderText(
        'Search by trace ID, operation, service, or user'
      )
    ).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', {name: 'Errors only'})).not.toBeInTheDocument();
  });

  it('tailors the search bar to the selected table', async () => {
    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByPlaceholderText(
        'Search by conversation ID, user, model, or message'
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Traces'}));
    expect(
      await screen.findByPlaceholderText(
        'Search by trace ID, operation, service, or user'
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'LLM Calls'}));
    expect(
      await screen.findByRole('row', {name: 'has:gen_ai.output.messages'})
    ).toBeInTheDocument();
  });

  it('only shows the cost chart and setup banner without agent or tool spans', async () => {
    let finishAgentOrToolRequest!: () => void;
    const agentOrToolRequestGate = new Promise<void>(resolve => {
      finishAgentOrToolRequest = resolve;
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({referrer: Referrer.CHART, query: LLM_QUERY})],
      body: {data: [{id: 'llm-span-id'}]},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [
        MockApiClient.matchQuery({referrer: Referrer.CHART, query: AGENT_OR_TOOL_QUERY}),
      ],
      body: {data: []},
      asyncDelay: agentOrToolRequestGate,
    });

    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByRole('button', {name: /^Chart interval:/})
    ).toBeInTheDocument();
    expect(screen.queryByText('Agent Runs')).not.toBeInTheDocument();
    expect(screen.queryByText('Estimated Cost')).not.toBeInTheDocument();
    expect(screen.queryByText('Tool Calls')).not.toBeInTheDocument();

    finishAgentOrToolRequest();

    const banner = await screen.findByText(MISSING_AGENT_SPANS_MESSAGE);
    const costChartTitle = screen.getByText('Estimated Cost');
    expect(screen.getByRole('button', {name: 'Set Up Agent Tracing'})).toHaveAttribute(
      'href',
      AI_AGENTS_GETTING_STARTED_DOCS_LINK
    );
    expect(screen.queryByText('Agent Runs')).not.toBeInTheDocument();
    expect(screen.queryByText('Tool Calls')).not.toBeInTheDocument();
    expect(
      banner.compareDocumentPosition(costChartTitle) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();

    await userEvent.click(screen.getByRole('button', {name: 'Dismiss banner'}));

    expect(screen.queryByText(MISSING_AGENT_SPANS_MESSAGE)).not.toBeInTheDocument();
    expect(screen.getByText('Estimated Cost')).toBeInTheDocument();
  });

  it('does not show the setup banner once it has been dismissed', async () => {
    localStorage.setItem(
      `${organization.id}:agents-charts-missing-agent-data-banner-dismissed`,
      Date.now().toString()
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({referrer: Referrer.CHART, query: LLM_QUERY})],
      body: {data: [{id: 'llm-span-id'}]},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [
        MockApiClient.matchQuery({referrer: Referrer.CHART, query: AGENT_OR_TOOL_QUERY}),
      ],
      body: {data: []},
    });

    render(<ConversationsOverviewPage />, {organization});

    expect(await screen.findByText('Estimated Cost')).toBeInTheDocument();
    expect(screen.queryByText('Agent Runs')).not.toBeInTheDocument();
    expect(screen.queryByText(MISSING_AGENT_SPANS_MESSAGE)).not.toBeInTheDocument();
  });

  it('does not show the banner when the selected time range has no LLM spans', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({referrer: Referrer.CHART})],
      body: {data: []},
    });

    render(<ConversationsOverviewPage />, {organization});

    expect(await screen.findByText('Estimated Cost')).toBeInTheDocument();
    expect(screen.queryByText('Agent Runs')).not.toBeInTheDocument();
    expect(screen.queryByText('Tool Calls')).not.toBeInTheDocument();
    expect(screen.queryByText(MISSING_AGENT_SPANS_MESSAGE)).not.toBeInTheDocument();
  });

  it('does not apply the table search to agent charts', async () => {
    const chartRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-timeseries/`,
      match: [MockApiClient.matchQuery({referrer: 'api.dashboards.widget.bar-chart'})],
      body: {timeSeries: []},
    });

    render(<ConversationsOverviewPage />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/agents/`,
          query: {query: 'span.op:http', statsPeriod: '13d'},
        },
      },
    });

    expect(await screen.findByText('Agent Runs')).toBeInTheDocument();
    await waitFor(() => expect(chartRequest).toHaveBeenCalled());
    const chartQueries = chartRequest.mock.calls.map(([, options]) =>
      JSON.stringify(options.query)
    );
    expect(chartQueries.join(' ')).not.toContain('span.op:http');
  });

  it('only shows the group breakdown in the full-screen view', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({referrer: Referrer.CHART})],
      body: {data: [{id: '1', 'sum(gen_ai.cost.total_tokens)': 12}]},
    });
    const tableRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({referrer: 'api.dashboards.tablewidget'})],
      body: {
        data: [
          {'gen_ai.response.model': 'test-model', 'sum(gen_ai.cost.total_tokens)': 12},
        ],
        meta: {
          fields: {
            'gen_ai.response.model': 'string',
            'sum(gen_ai.cost.total_tokens)': 'currency',
          },
          units: {},
        },
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-timeseries/`,
      body: {
        timeSeries: [
          TimeSeriesFixture({
            yAxis: 'sum(gen_ai.cost.total_tokens)',
            groupBy: [{key: 'gen_ai.response.model', value: 'test-model'}],
            meta: {valueType: 'currency', valueUnit: null, interval: 1_800_000},
          }),
          TimeSeriesFixture({
            yAxis: 'sum(gen_ai.cost.total_tokens)',
            groupBy: [{key: 'gen_ai.response.model', value: 'other-model'}],
            meta: {valueType: 'currency', valueUnit: null, interval: 1_800_000},
          }),
        ],
      },
    });
    const tableState = {query: 'span.op:http', sort: '-age', cursor: '0:10:0'};
    const {router} = render(
      <Fragment>
        <ConversationsOverviewPage />
        <GlobalModal />
      </Fragment>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/explore/agents/`,
            query: tableState,
          },
        },
      }
    );

    expect(await screen.findByText(/^\$12/)).toBeInTheDocument();
    expect(screen.queryByText('test-model')).not.toBeInTheDocument();
    expect(tableRequest).not.toHaveBeenCalled();

    const [fullScreenButton] = screen.getAllByRole('button', {
      name: 'Open Full-Screen View',
    });
    await userEvent.click(fullScreenButton!);

    const dialog = await screen.findByRole('dialog');
    expect(
      await within(dialog).findByRole('cell', {name: /test-model/})
    ).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('link', {name: /Estimated Cost/}));
    await waitFor(() =>
      expect(tableRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({sort: ['sum(gen_ai.cost.total_tokens)']}),
        })
      )
    );
    expect(router.location.query).toEqual(tableState);

    await userEvent.click(within(dialog).getByRole('button', {name: 'Close Modal'}));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(router.location.query).toEqual(tableState);
  });

  it('changes the interval for all agent charts', async () => {
    const {router} = render(<ConversationsOverviewPage />, {organization});

    await userEvent.click(await screen.findByRole('button', {name: /^Chart interval:/}));
    await userEvent.click(screen.getByRole('option', {name: '3 hours'}));

    await waitFor(() => {
      expect(router.location.query.interval).toBe('3h');
    });
    expect(
      screen.getByRole('button', {name: 'Chart interval: 3 hours'})
    ).toBeInTheDocument();
  });

  it('defaults to traces and shows conversation onboarding on demand', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    render(<ConversationsOverviewPage />, {organization});

    expect(await screen.findByRole('tab', {name: 'Traces'})).toHaveAttribute(
      'aria-selected',
      'true'
    );

    expect(trackAnalytics).not.toHaveBeenCalledWith(
      'conversations.onboarding.page-view',
      expect.anything()
    );
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.table.page-view',
      expect.objectContaining({tab: 'traces'})
    );

    await userEvent.click(screen.getByRole('tab', {name: 'Conversations'}));

    expect(
      await screen.findByRole('tab', {name: 'Conversations', selected: true})
    ).toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.onboarding.page-view',
      expect.objectContaining({empty_state: 'no_conversations'})
    );
    expect(
      screen.queryByRole('combobox', {name: 'Add a search term'})
    ).not.toBeInTheDocument();
    expect(screen.getByText('Agent Runs')).toBeInTheDocument();
    expect(await screen.findByRole('button', {name: 'Copy prompt'})).toBeInTheDocument();
  });

  it('tracks a table page view for each tab', async () => {
    render(<ConversationsOverviewPage />, {organization});

    await waitFor(() =>
      expect(trackAnalytics).toHaveBeenCalledWith(
        'conversations.table.page-view',
        expect.objectContaining({tab: 'conversations'})
      )
    );

    await userEvent.click(await screen.findByRole('tab', {name: 'Traces'}));
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.table.page-view',
      expect.objectContaining({tab: 'traces'})
    );

    await userEvent.click(screen.getByRole('tab', {name: 'LLM Calls'}));
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.table.page-view',
      expect.objectContaining({tab: 'spans'})
    );
  });

  it('tracks adding an agent chart to a dashboard', async () => {
    render(<ConversationsOverviewPage />, {organization});

    const [widgetActions] = await screen.findAllByRole('button', {
      name: 'Widget actions',
    });
    await userEvent.click(widgetActions!);
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Add to Dashboard'}));

    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.save_as',
      expect.objectContaining({
        chart: 'explore-agents-estimated-cost',
        save_type: 'dashboard',
      })
    );
  });

  it('shows conversation onboarding without data tabs when there are no gen AI spans', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', hasInsightsAgentMonitoring: false}),
    ]);

    render(<ConversationsOverviewPage />, {organization});

    expect(await screen.findByRole('button', {name: 'Copy prompt'})).toBeInTheDocument();
    expect(screen.queryByRole('tab', {name: 'Conversations'})).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', {name: 'Traces'})).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', {name: 'LLM Calls'})).not.toBeInTheDocument();
    expect(screen.queryByText('Agent Runs')).not.toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.onboarding.page-view',
      expect.objectContaining({empty_state: 'no_agent_spans'})
    );
  });

  it('offers to switch to other projects that send AI data', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', hasInsightsAgentMonitoring: false}),
      ProjectFixture({id: '2', slug: 'ai-project', hasInsightsAgentMonitoring: true}),
    ]);

    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByText('AI data was found in 1 other project.')
    ).toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.onboarding.page-view',
      expect.objectContaining({other_projects_with_data: 1})
    );
    await userEvent.click(screen.getByRole('button', {name: 'View AI data'}));
    expect(PageFiltersStore.getState().selection.projects).toEqual([2]);
  });

  it('shows agent data without the project flag or conversation IDs', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', hasInsightsAgentMonitoring: false}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [
        MockApiClient.matchQuery({
          query: '(has:gen_ai.operation.type OR has:gen_ai.conversation.id)',
        }),
      ],
      body: {data: [{id: 'llm-span-id'}]},
    });

    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByRole('tab', {name: 'Traces', selected: true})
    ).toBeInTheDocument();
    expect(await screen.findByText('Agent Runs')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Copy prompt'})).not.toBeInTheDocument();
  });

  it('shows conversations without the project flag', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', hasInsightsAgentMonitoring: false}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [MockApiClient.matchQuery({query: 'has:gen_ai.conversation.id'})],
      body: {data: [{id: 'conversation-span-id'}]},
    });

    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByRole('tab', {name: 'Conversations', selected: true})
    ).toBeInTheDocument();
    expect(await screen.findByText('Agent Runs')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Copy prompt'})).not.toBeInTheDocument();
  });

  it('keeps data tabs available if the availability check fails', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', hasInsightsAgentMonitoring: false}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      match: [
        MockApiClient.matchQuery({
          query: '(has:gen_ai.operation.type OR has:gen_ai.conversation.id)',
        }),
      ],
      statusCode: 500,
      body: {detail: 'Unavailable'},
    });

    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByRole('tab', {name: 'Traces', selected: true})
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Copy prompt'})).not.toBeInTheDocument();
  });

  it('shows agentic spans in the LLM Calls tab', async () => {
    localStorage.clear();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    render(<ConversationsOverviewPage />, {organization});

    await userEvent.click(await screen.findByRole('tab', {name: 'LLM Calls'}));

    expect(
      await screen.findByRole('tab', {name: 'LLM Calls', selected: true})
    ).toBeInTheDocument();
    expect(await screen.findByTestId('spans-table')).toBeInTheDocument();
  });

  it('only shows the missing messages alert on the Conversations tab', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [
        {
          conversationId: 'conversation-id',
          endTimestamp: 2000,
          errors: 0,
          firstInput: null,
          lastOutput: null,
          llmCalls: 1,
          startTimestamp: 1000,
          timeSpan: 1000,
          toolCalls: 0,
          toolErrors: 0,
          toolNames: [],
          totalCost: null,
          totalTokens: 100,
          traceCount: 1,
          traceIds: ['trace-id'],
          user: null,
        },
      ],
    });
    render(<ConversationsOverviewPage />, {organization});

    expect(
      await screen.findByText(/These conversations' inputs and outputs weren't captured/)
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Traces'}));
    expect(
      screen.queryByText(/These conversations' inputs and outputs weren't captured/)
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'LLM Calls'}));
    expect(
      screen.queryByText(/These conversations' inputs and outputs weren't captured/)
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Conversations'}));
    expect(
      await screen.findByText(/These conversations' inputs and outputs weren't captured/)
    ).toBeInTheDocument();
  });

  it('does not load recent searches for conversations', async () => {
    const recentSearchRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [{query: 'span.op:http'}],
    });
    render(<ConversationsOverviewPage />, {organization});

    await userEvent.click(
      await screen.findByRole('combobox', {name: 'Add a search term'})
    );

    expect(recentSearchRequest).not.toHaveBeenCalled();
    expect(screen.queryByTestId('recent-filter-key')).not.toBeInTheDocument();
  });

  it('sorts conversation aliases above matching span attributes', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [
        {key: 'ai.toolCall.args', name: 'ai.toolCall.args', attributeType: 'string'},
        {key: 'ai.toolCall.result', name: 'ai.toolCall.result', attributeType: 'string'},
        {
          key: 'ai.response.toolCalls',
          name: 'ai.response.toolCalls',
          attributeType: 'string',
        },
      ],
    });

    render(<ConversationsOverviewPage />, {organization});

    await userEvent.click(
      await screen.findByRole('combobox', {name: 'Add a search term'})
    );
    await userEvent.keyboard('toolca');

    await screen.findByRole('option', {name: 'conversation.toolCalls'});

    // Options render the key followed by its value type, e.g. "conversation.toolCallsinteger".
    const matchedKeys = screen
      .getAllByRole('option')
      .map(option => option.textContent ?? '')
      .filter(text => text.includes('toolCall') || text.includes('toolErrors'));

    // Both table-header aliases win over the raw span attributes, even though
    // `ai.toolCall.args` matches the input more literally.
    expect(matchedKeys[0]).toMatch(/^conversation\.toolCalls/);
    expect(matchedKeys[1]).toMatch(/^conversation\.toolErrors/);
  });

  it('filters conversations by classifier result', async () => {
    const classifiersOrganization = OrganizationFixture({features: ['classifiers-ui']});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/classifiers/`,
      match: [MockApiClient.matchQuery({query: 'dataset:conversation'})],
      body: [
        TelemetryClassifierFixture({resultAttribute: 'user_frustration'}),
        TelemetryClassifierFixture({
          resultAttribute: 'user_mood',
          outputType: 'choice',
          binaryThreshold: null,
        }),
      ],
    });
    const conversationsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [],
    });

    render(<ConversationsOverviewPage />, {organization: classifiersOrganization});

    await userEvent.click(
      await screen.findByRole('combobox', {name: 'Add a search term'})
    );
    const option = await screen.findByRole('option', {
      name: 'sentry.enrichment.user_frustration',
    });
    expect(
      screen.queryByRole('option', {name: 'sentry.enrichment.user_mood'})
    ).not.toBeInTheDocument();
    await userEvent.click(option);
    await userEvent.click(await screen.findByRole('option', {name: 'false'}));
    await userEvent.keyboard('{Enter}');

    await waitFor(() =>
      expect(conversationsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({
            query: 'sentry.enrichment.user_frustration:false',
          }),
        })
      )
    );
  });

  it('offers conversation aggregate aliases as filters', async () => {
    render(<ConversationsOverviewPage />, {organization});

    await userEvent.click(
      await screen.findByRole('combobox', {name: 'Add a search term'})
    );

    const aliases = [
      'conversation.age',
      'conversation.timeSpan',
      'conversation.generationDuration',
      'conversation.errors',
      'conversation.messages',
      'conversation.toolCalls',
      'conversation.totalTokens',
      'conversation.inputTokens',
      'conversation.outputTokens',
      'conversation.totalCost',
      'conversation.toolErrors',
    ];
    const options = await screen.findAllByRole('option');

    aliases.forEach((alias, index) => {
      expect(options[index]).toHaveAccessibleName(alias);
    });

    await userEvent.keyboard('{ArrowDown}');
    expect(
      await screen.findByText("Time of the conversation's latest span.")
    ).toBeInTheDocument();

    await userEvent.click(
      screen.getByRole('option', {name: 'conversation.generationDuration'})
    );
    expect(
      await screen.findByRole('row', {name: 'conversation.generationDuration:>10ms'})
    ).toBeInTheDocument();
  });

  describe('when a search finds no conversations', () => {
    const conversationsUrl = `/organizations/${organization.slug}/agents/conversations/`;
    const missingConversationIdQuery = `(${LLM_QUERY} !has:gen_ai.conversation.id)`;

    function mockLlmCallsWithoutConversationId(query: string, data: unknown[]) {
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data},
        match: [
          MockApiClient.matchQuery({
            query: `${missingConversationIdQuery} and (${query})`,
          }),
        ],
      });
    }

    async function search(query: string) {
      await userEvent.click(
        await screen.findByRole('combobox', {name: 'Add a search term'})
      );
      await userEvent.paste(query);
      await userEvent.keyboard('{Enter}');
    }

    beforeEach(() => {
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    });

    it('switches to LLM Calls if matches have no conversation ID', async () => {
      const llmCallsRequest = mockLlmCallsWithoutConversationId('trace:abc', [
        {id: 'llm-span-id'},
      ]);
      const {router} = render(<ConversationsOverviewPage />, {organization});

      await search('trace:abc');

      expect(
        await screen.findByRole('tab', {name: 'LLM Calls', selected: true})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual(
        expect.objectContaining({query: 'trace:abc', table: 'spans'})
      );
      expect(llmCallsRequest).toHaveBeenCalledTimes(1);

      await userEvent.click(screen.getByRole('tab', {name: 'Conversations'}));
      expect(await screen.findByText('No results found')).toBeVisible();
      expect(
        screen.getByRole('tab', {name: 'Conversations', selected: true})
      ).toBeInTheDocument();
      expect(llmCallsRequest).toHaveBeenCalledTimes(1);
    });

    it('stays on Conversations if no LLM calls match either', async () => {
      const llmCallsRequest = mockLlmCallsWithoutConversationId('trace:abc', []);
      render(<ConversationsOverviewPage />, {organization});

      await search('trace:abc');

      await waitFor(() => expect(llmCallsRequest).toHaveBeenCalledTimes(1));
      expect(await screen.findByText('No results found')).toBeVisible();
      expect(
        screen.getByRole('tab', {name: 'Conversations', selected: true})
      ).toBeInTheDocument();
    });

    it.each([
      ['uses conversation fields', 'conversation.errors:<5', {}],
      ['only includes errors', 'trace:abc', {errorsOnly: 'true'}],
    ])('stays on Conversations if the search %s', async (_, query, urlQuery) => {
      const conversationsRequest = MockApiClient.addMockResponse({
        url: conversationsUrl,
        body: [],
      });
      const llmCallsRequest = mockLlmCallsWithoutConversationId(query, [
        {id: 'llm-span-id'},
      ]);
      const {router} = render(<ConversationsOverviewPage />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/explore/agents/`,
            query: urlQuery,
          },
        },
      });

      await search(query);

      await waitFor(() => expect(router.location.query.query).toBe(query));
      await waitFor(() => expect(conversationsRequest).toHaveBeenCalledTimes(2));
      expect(await screen.findByText('No results found')).toBeVisible();
      expect(llmCallsRequest).not.toHaveBeenCalled();
      expect(
        screen.getByRole('tab', {name: 'Conversations', selected: true})
      ).toBeInTheDocument();
    });
  });
});
