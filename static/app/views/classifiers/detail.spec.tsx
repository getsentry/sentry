import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {TelemetryClassifierFixture} from 'sentry-fixture/telemetryClassifier';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Organization} from 'sentry/types/organization';

import {Referrer} from './constants';
import ClassifierDetail from './detail';

const RESULT_FIELD = 'tags[sentry.enrichment.user_frustration,number]';
const TOTAL_FIELDS = ['count_unique(gen_ai.conversation.id)', 'count_unique(user)'];

function getResultCountFields(resultQuery: string) {
  return [
    `count_unique_if(\`${resultQuery}\`,gen_ai.conversation.id)`,
    `count_unique_if(\`${resultQuery}\`,user)`,
  ] as const;
}

function ConversationFixture(conversationId: string, title: string) {
  return {
    conversationId,
    endTimestamp: 2000,
    errors: 0,
    firstInput: null,
    generationDuration: 5000,
    inputTokens: 10,
    lastOutput: null,
    llmCalls: 3,
    outputTokens: 20,
    projectId: 1,
    startTimestamp: 1000,
    timeSpan: 1000,
    title,
    toolCalls: 0,
    toolErrors: 0,
    toolNames: [],
    totalCost: null,
    totalTokens: 100,
    traceCount: 1,
    traceIds: ['trace-1'],
    user: null,
  };
}

const DISABLED_MESSAGE =
  'This classifier is disabled and is not classifying new conversations.';

describe('ClassifierDetail', () => {
  const organization = OrganizationFixture({features: ['classifiers-ui']});
  const detailUrl = `/organizations/${organization.slug}/classifiers/10/`;
  const monitorsUrl = `/organizations/${organization.slug}/detectors/`;
  const timeSeriesUrl = `/organizations/${organization.slug}/events-timeseries/`;
  const eventsUrl = `/organizations/${organization.slug}/events/`;
  const conversationsUrl = `/organizations/${organization.slug}/agents/conversations/`;

  function renderDetail(
    org: Organization = organization,
    query: Record<string, string> = {}
  ) {
    return render(<ClassifierDetail />, {
      organization: org,
      initialRouterConfig: {
        location: {pathname: `/organizations/${org.slug}/seer/classifiers/10/`, query},
        route: '/organizations/:orgId/seer/classifiers/:classifierId/',
      },
    });
  }

  function mockClassifier(params: Parameters<typeof TelemetryClassifierFixture>[0] = {}) {
    return MockApiClient.addMockResponse({
      url: detailUrl,
      body: TelemetryClassifierFixture({
        id: '10',
        dateAdded: '2017-01-01T00:00:00Z',
        ...params,
      }),
    });
  }

  function mockCounts(counts: Record<string, number>) {
    return MockApiClient.addMockResponse({
      url: eventsUrl,
      body: {data: [counts]},
      match: [MockApiClient.matchQuery({referrer: Referrer.DETAIL_CONVERSATION_COUNT})],
    });
  }

  function mockConversations(...conversations: Array<[id: string, title: string]>) {
    return MockApiClient.addMockResponse({
      url: conversationsUrl,
      body: conversations.map(([id, title]) => ConversationFixture(id, title)),
    });
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([ProjectFixture({id: '1', slug: 'frontend'})]);
    MockApiClient.addMockResponse({url: timeSeriesUrl, body: {timeSeries: []}});
    MockApiClient.addMockResponse({url: eventsUrl, body: {data: []}});
    MockApiClient.addMockResponse({url: conversationsUrl, body: []});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });
    MockApiClient.addMockResponse({url: monitorsUrl, body: []});
  });

  it('renders the classifier name and dataset', async () => {
    mockClassifier({
      name: 'Stuck in a loop',
      dataset: 'conversation',
      filterQuery: '(gen_ai.agent.name:planner) AND (conversation.messages:>10)',
    });

    renderDetail();

    expect(await screen.findByText('Stuck in a loop')).toBeInTheDocument();
    expect(await screen.findByRole('heading', {name: 'Details'})).toBeInTheDocument();
    expect(screen.getByText('Dataset')).toBeInTheDocument();
    expect(screen.getByText('Conversations')).toBeInTheDocument();
    expect(screen.getByText('Result attribute')).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Filters'})).toBeInTheDocument();
    expect(screen.getByText('gen_ai.agent.name')).toBeInTheDocument();
    expect(screen.getByText('conversation.messages')).toBeInTheDocument();
    expect(screen.queryByText('AND')).not.toBeInTheDocument();
    expect(
      await screen.findByRole('heading', {name: 'No results found'})
    ).toBeInTheDocument();
  });

  it('groups filters joined by OR', async () => {
    mockClassifier({
      filterQuery: '(gen_ai.agent.name:seer_chat OR gen_ai.function_id:seer_chat)',
    });

    renderDetail();

    expect(await screen.findByText('gen_ai.agent.name')).toBeInTheDocument();
    expect(screen.getByText('gen_ai.function_id')).toBeInTheDocument();
    expect(screen.getByText('Any of')).toBeInTheDocument();
  });

  it('shows the environment and agent selectors apart from the search', async () => {
    mockClassifier({
      filterQuery:
        '(environment:["production"] (gen_ai.agent.name:["seer_chat"] OR gen_ai.function_id:["seer_chat"])) and (conversation.messages:>10)',
    });

    renderDetail();

    expect(await screen.findByText('Environment')).toBeInTheDocument();
    expect(screen.getByText('production')).toBeInTheDocument();
    expect(screen.getByText('Agent')).toBeInTheDocument();
    expect(screen.getByText('seer_chat')).toBeInTheDocument();
    expect(screen.getByText('conversation.messages')).toBeInTheDocument();
    expect(screen.queryByText('gen_ai.agent.name')).not.toBeInTheDocument();
  });

  it('shows the prebuilt type and description', async () => {
    mockClassifier({
      name: 'Frustration on checkout',
      prebuiltClassifierName: 'User frustration',
      prebuiltClassifierDescription: 'When users express frustration.',
    });

    renderDetail();

    expect(await screen.findByText('User frustration')).toBeInTheDocument();
    expect(
      within(screen.getByRole('complementary')).getByText(
        'When users express frustration.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Type')).toBeInTheDocument();
  });

  it('shows the prompt for a custom classifier', async () => {
    mockClassifier({
      prebuiltClassifierKey: null,
      prebuiltClassifierName: null,
      prebuiltClassifierDescription: null,
      naturalLanguagePrompt: 'Find repeated requests.',
    });

    renderDetail();

    expect(await screen.findByText('Custom')).toBeInTheDocument();
    expect(
      within(screen.getByRole('complementary')).getByText('Find repeated requests.')
    ).toBeInTheDocument();
  });

  it('hides the filters when the classifier has no search query', async () => {
    mockClassifier({filterQuery: ''});

    renderDetail();

    expect(await screen.findByRole('heading', {name: 'Details'})).toBeInTheDocument();
    expect(screen.queryByRole('heading', {name: 'Filters'})).not.toBeInTheDocument();
  });

  it('shows matching conversations and users as a share of all classified ones', async () => {
    mockClassifier();
    const [matchedConversations, matchedUsers] = getResultCountFields(
      `${RESULT_FIELD}:>=0.8`
    );
    const countRequest = mockCounts({
      'count_unique(gen_ai.conversation.id)': 1234,
      'count_unique(user)': 80,
      [matchedConversations]: 56,
      [matchedUsers]: 20,
    });

    renderDetail();

    expect(
      await screen.findByText('56 of 1.2K classified conversations (4.5%)')
    ).toBeInTheDocument();
    expect(screen.getByText('20 of 80 users (25%)')).toBeInTheDocument();
    expect(countRequest).toHaveBeenCalledWith(
      eventsUrl,
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'enrichment_attributes',
          field: [...TOTAL_FIELDS, matchedConversations, matchedUsers],
          query: `has:${RESULT_FIELD}`,
          project: [1],
          statsPeriod: '24h',
        }),
      })
    );
  });

  it('waits for the first results of a new classifier', async () => {
    mockClassifier({dateAdded: new Date().toISOString()});

    renderDetail();

    expect(await screen.findByText('Waiting for the first results')).toBeInTheDocument();
    expect(screen.queryByText('Classification results')).not.toBeInTheDocument();
  });

  it('shows no share when nothing was classified', async () => {
    mockClassifier();

    renderDetail();

    expect(await screen.findByText('0 classified conversations')).toBeInTheDocument();
    expect(screen.getByText('0 users')).toBeInTheDocument();
  });

  it('resets the table cursor when the time range changes', async () => {
    mockClassifier();

    const {router} = renderDetail(organization, {tableCursor: '0:20:0'});

    await userEvent.click(
      await screen.findByRole('button', {name: '24H', expanded: false})
    );
    await userEvent.click(screen.getByRole('option', {name: 'Last 7 days'}));

    await waitFor(() => expect(router.location.query.statsPeriod).toBe('7d'));
    expect(router.location.query.tableCursor).toBeUndefined();
  });

  it('only offers time ranges up to 30 days', async () => {
    mockClassifier();

    renderDetail();

    await userEvent.click(
      await screen.findByRole('button', {name: '24H', expanded: false})
    );
    expect(screen.getByRole('option', {name: 'Last 30 days'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 90 days'})).not.toBeInTheDocument();
  });

  it('clamps a time range longer than 30 days to 30 days', async () => {
    mockClassifier();

    const {router} = renderDetail(organization, {statsPeriod: '90d'});

    await waitFor(() => expect(router.location.query.statsPeriod).toBe('30d'));
  });

  it('scopes the results to the selected environment and time range', async () => {
    mockClassifier();
    const countRequest = mockCounts({'count_unique(gen_ai.conversation.id)': 5});
    const timeSeriesRequest = MockApiClient.addMockResponse({
      url: timeSeriesUrl,
      body: {timeSeries: []},
    });
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'frontend', environments: ['production']}),
    ]);

    renderDetail(organization, {environment: 'production', statsPeriod: '7d'});

    expect(await screen.findByRole('button', {name: 'Disable'})).toBeInTheDocument();
    const scopedQuery = expect.objectContaining({
      query: expect.objectContaining({environment: ['production'], statsPeriod: '7d'}),
    });
    await waitFor(() =>
      expect(countRequest).toHaveBeenCalledWith(eventsUrl, scopedQuery)
    );
    expect(timeSeriesRequest).toHaveBeenCalledWith(timeSeriesUrl, scopedQuery);
  });

  it('hides the environment filter when the classifier query sets one', async () => {
    mockClassifier({filterQuery: 'environment:staging'});
    const countRequest = mockCounts({'count_unique(gen_ai.conversation.id)': 5});
    const conversationsRequest = mockConversations();
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'frontend', environments: ['production']}),
    ]);

    renderDetail(organization, {environment: 'production'});

    expect(await screen.findByRole('button', {name: 'Disable'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'production'})).not.toBeInTheDocument();
    await waitFor(() =>
      expect(countRequest).toHaveBeenCalledWith(
        eventsUrl,
        expect.objectContaining({query: expect.objectContaining({environment: []})})
      )
    );
    expect(conversationsRequest).toHaveBeenLastCalledWith(
      conversationsUrl,
      expect.objectContaining({query: expect.objectContaining({environment: []})})
    );
  });

  it.each([
    {results: 'matches', query: 'sentry.enrichment.user_frustration:true'},
    {results: 'non-matches', query: 'sentry.enrichment.user_frustration:false'},
    {
      results: 'all',
      query:
        '(sentry.enrichment.user_frustration:true OR sentry.enrichment.user_frustration:false)',
    },
  ])('lists the conversations for $results', async ({results, query}) => {
    mockClassifier();
    const conversationsRequest = mockConversations(['conv-1', 'First conversation']);

    renderDetail(organization, {results});

    expect(await screen.findByText('First conversation')).toBeInTheDocument();
    expect(screen.getAllByRole('columnheader').map(header => header.textContent)).toEqual(
      ['Conversation', 'Age']
    );
    expect(conversationsRequest).toHaveBeenCalledWith(
      conversationsUrl,
      expect.objectContaining({
        query: expect.objectContaining({
          query,
          per_page: 20,
          project: [1],
          statsPeriod: '24h',
        }),
      })
    );
  });

  it('searches the classified conversations', async () => {
    mockClassifier();
    const conversationsRequest = mockConversations(['conv-1', 'First conversation']);

    const {router} = renderDetail(organization, {tableCursor: '0:1:0'});

    await screen.findByText('First conversation');
    await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
    await userEvent.paste('conversation.errors:>0');
    await userEvent.keyboard('{Enter}');

    await waitFor(() =>
      expect(conversationsRequest).toHaveBeenLastCalledWith(
        conversationsUrl,
        expect.objectContaining({
          query: expect.objectContaining({
            query:
              '(sentry.enrichment.user_frustration:true) and (conversation.errors:>0)',
          }),
        })
      )
    );
    expect(router.location.query.tableCursor).toBeUndefined();
  });

  it("opens a classified conversation in the classifier's project", async () => {
    mockClassifier();
    mockConversations(['conv-1', 'First conversation']);

    const {router} = renderDetail();

    await userEvent.click(await screen.findByText('First conversation'));

    expect(router.location.pathname).toContain('/conv-1/');
    expect(router.location.query.project).toBe('1');
  });

  it('charts the classifier instances at the selected interval', async () => {
    mockClassifier();
    const timeSeriesRequest = MockApiClient.addMockResponse({
      url: timeSeriesUrl,
      body: {timeSeries: [TimeSeriesFixture({yAxis: `count(${RESULT_FIELD})`})]},
    });

    renderDetail();

    expect(await screen.findByText('Instances')).toBeInTheDocument();
    expect(timeSeriesRequest).toHaveBeenCalledWith(
      timeSeriesUrl,
      expect.objectContaining({
        query: expect.objectContaining({
          project: [1],
          statsPeriod: '24h',
          interval: '30m',
        }),
      })
    );

    await userEvent.click(screen.getByRole('button', {name: '30 minutes'}));
    await userEvent.click(screen.getByRole('option', {name: '10 minutes'}));

    expect(timeSeriesRequest).toHaveBeenLastCalledWith(
      timeSeriesUrl,
      expect.objectContaining({query: expect.objectContaining({interval: '10m'})})
    );
  });

  it('filters the results to non-matches', async () => {
    mockClassifier();
    const nonMatchFields = getResultCountFields(`${RESULT_FIELD}:<0.8`);
    const countRequest = mockCounts({
      'count_unique(gen_ai.conversation.id)': 4,
      [nonMatchFields[0]]: 3,
    });
    const timeSeriesRequest = MockApiClient.addMockResponse({
      url: timeSeriesUrl,
      body: {timeSeries: []},
    });

    const {router} = renderDetail(organization, {tableCursor: '0:20:0'});

    await userEvent.click(await screen.findByRole('button', {name: 'Show matches'}));
    await userEvent.click(screen.getByRole('option', {name: 'Show non-matches'}));

    expect(
      await screen.findByText('3 of 4 classified conversations (75%)')
    ).toBeInTheDocument();
    expect(router.location.query.results).toBe('non-matches');
    expect(router.location.query.tableCursor).toBeUndefined();
    expect(countRequest).toHaveBeenLastCalledWith(
      eventsUrl,
      expect.objectContaining({
        query: expect.objectContaining({field: [...TOTAL_FIELDS, ...nonMatchFields]}),
      })
    );
    expect(timeSeriesRequest).toHaveBeenCalledTimes(1);
  });

  it('hides the result filter for non-binary classifiers', async () => {
    mockClassifier({outputType: 'score', binaryThreshold: null});
    mockCounts({'count_unique(gen_ai.conversation.id)': 1, 'count_unique(user)': 2});

    renderDetail(organization, {results: 'non-matches'});

    expect(await screen.findByRole('button', {name: 'Disable'})).toBeInTheDocument();
    expect(await screen.findByText('1 classified conversation')).toBeInTheDocument();
    expect(screen.getByText('2 users')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Show non-matches'})
    ).not.toBeInTheDocument();
  });

  it('shows a not found message when the classifier does not exist', async () => {
    MockApiClient.addMockResponse({
      url: detailUrl,
      statusCode: 404,
      body: {detail: 'Not found'},
    });

    renderDetail();

    expect(
      await screen.findByText('The classifier could not be found.')
    ).toBeInTheDocument();
  });

  it('disables the classifier after confirming', async () => {
    mockClassifier({status: 'enabled'});
    const updateRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: TelemetryClassifierFixture({id: '10', status: 'disabled'}),
    });

    renderDetail();
    renderGlobalModal();

    await userEvent.click(await screen.findByRole('button', {name: 'Disable'}));
    const modal = await screen.findByRole('dialog');
    expect(
      within(modal).getByText(
        'Are you sure you want to disable this classifier? New conversations will no longer be classified.'
      )
    ).toBeInTheDocument();
    expect(updateRequest).not.toHaveBeenCalled();

    await userEvent.click(within(modal).getByRole('button', {name: 'Disable'}));

    expect(updateRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({data: {status: 'disabled'}})
    );
    expect(await screen.findByText(DISABLED_MESSAGE)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Enable'})).toBeInTheDocument();
  });

  it('enables a disabled classifier', async () => {
    mockClassifier({status: 'disabled'});
    const updateRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: TelemetryClassifierFixture({id: '10', status: 'enabled'}),
    });

    renderDetail();

    expect(await screen.findByText(DISABLED_MESSAGE)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Enable'}));

    expect(updateRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({data: {status: 'enabled'}})
    );
    expect(await screen.findByRole('button', {name: 'Disable'})).toBeInTheDocument();
    expect(screen.queryByText(DISABLED_MESSAGE)).not.toBeInTheDocument();
  });

  it('lets members with project access change the status', async () => {
    mockClassifier({status: 'enabled'});

    renderDetail(
      OrganizationFixture({features: ['classifiers-ui'], access: ['org:read']})
    );

    expect(await screen.findByRole('button', {name: 'Disable'})).toBeEnabled();
  });

  it('disables the status toggle and renaming without project access', async () => {
    mockClassifier({name: 'Old name', status: 'enabled'});
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'frontend', access: []}),
    ]);

    renderDetail(
      OrganizationFixture({features: ['classifiers-ui'], access: ['org:read']})
    );

    expect(await screen.findByRole('button', {name: 'Disable'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.click(screen.getByRole('heading', {name: 'Old name'}));
    expect(
      screen.queryByRole('textbox', {name: 'Edit classifier name'})
    ).not.toBeInTheDocument();
  });

  it('renames the classifier from the title', async () => {
    mockClassifier({name: 'Old name'});
    const updateRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: TelemetryClassifierFixture({id: '10', name: 'New name'}),
    });

    renderDetail();

    await userEvent.click(await screen.findByRole('heading', {name: 'Old name'}));
    const input = screen.getByRole('textbox', {name: 'Edit classifier name'});
    await userEvent.clear(input);
    await userEvent.type(input, 'New name{Enter}');

    expect(await screen.findByRole('heading', {name: 'New name'})).toBeInTheDocument();
    expect(updateRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({data: {name: 'New name'}})
    );
  });

  it('restores the old title when renaming fails', async () => {
    mockClassifier({name: 'Old name'});
    // Mocked error responses fail instantly, so reject a pending request instead
    const {promise, reject} = Promise.withResolvers<never>();
    MockApiClient.addMockResponse({url: detailUrl, method: 'PUT', body: promise});

    renderDetail();

    await userEvent.click(await screen.findByRole('heading', {name: 'Old name'}));
    const input = screen.getByRole('textbox', {name: 'Edit classifier name'});
    await userEvent.clear(input);
    await userEvent.type(input, 'New name{Enter}');
    expect(screen.getByRole('heading', {name: 'New name'})).toBeInTheDocument();
    reject(new Error('Request failed'));

    expect(await screen.findByText('Failed to rename classifier')).toBeInTheDocument();
    expect(await screen.findByRole('heading', {name: 'Old name'})).toBeInTheDocument();
  });

  it('deletes the classifier after confirming', async () => {
    mockClassifier();
    const deleteRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'DELETE',
    });

    const {router} = renderDetail();
    renderGlobalModal();

    await userEvent.click(await screen.findByRole('button', {name: 'Delete'}));
    const modal = await screen.findByRole('dialog');
    expect(
      within(modal).getByText(
        'Are you sure you want to delete this classifier and its monitors? This action cannot be undone.'
      )
    ).toBeInTheDocument();
    expect(deleteRequest).not.toHaveBeenCalled();

    await userEvent.click(within(modal).getByRole('button', {name: 'Delete'}));

    expect(deleteRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({method: 'DELETE'})
    );
    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/seer/classifiers/`
      )
    );
  });

  it('does not delete the classifier when cancelling', async () => {
    mockClassifier();
    const deleteRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'DELETE',
    });

    renderDetail();
    renderGlobalModal();

    await userEvent.click(await screen.findByRole('button', {name: 'Delete'}));
    const modal = await screen.findByRole('dialog');
    await userEvent.click(within(modal).getByRole('button', {name: 'Cancel'}));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(deleteRequest).not.toHaveBeenCalled();
  });

  it('disables the delete button without project access', async () => {
    mockClassifier();
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'frontend', access: []}),
    ]);

    renderDetail(
      OrganizationFixture({features: ['classifiers-ui'], access: ['org:read']})
    );

    expect(await screen.findByRole('button', {name: 'Delete'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it("lists the classifier's monitors", async () => {
    mockClassifier();
    MockApiClient.addMockResponse({
      url: monitorsUrl,
      body: [MetricDetectorFixture({id: '7', name: 'Too many matches'})],
      match: [
        MockApiClient.matchQuery({
          query: '!type:issue_stream type:metric_issue classifier:10',
        }),
      ],
    });

    renderDetail(organization);

    expect(
      await screen.findByRole('link', {name: /Too many matches/})
    ).toBeInTheDocument();
    expect(screen.getByText(/Above 8/)).toHaveTextContent('Above 8 in 1 minute');
  });

  it('opens the monitor form filled in from the classifier', async () => {
    mockClassifier({name: 'User frustration'});

    const {router} = renderDetail(
      OrganizationFixture({
        access: ['alerts:write', 'org:read', 'project:read'],
        features: ['classifiers-ui'],
      })
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Set up alerts'}));

    expect(router.location.pathname).toBe(
      `/organizations/${organization.slug}/monitors/new/settings/`
    );
    expect(router.location.query.detectorType).toBe('metric_issue');
    expect(JSON.parse(router.location.query.draft as string)).toEqual({
      aggregateFunction: 'count_unique(gen_ai.conversation.id)',
      classifierId: 10,
      dataset: 'classifiers',
      name: 'User frustration: too many matches',
      projectId: '1',
      query: `${RESULT_FIELD}:>=0.8`,
    });
  });
});
