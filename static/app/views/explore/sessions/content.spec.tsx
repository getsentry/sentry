import {OrganizationFixture} from 'sentry-fixture/organization';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {DEFAULT_HEALTH_MARKERS, markerRateField} from './api';
import SessionsContent from './content';
import type {HealthMarker, SessionRegression, SessionRow} from './types';

const organization = OrganizationFixture({features: ['sessions-v2']});
const base = `/organizations/${organization.slug}`;

function SessionRowFixture(params: Partial<SessionRow> = {}): SessionRow {
  return {
    sessionId: '6361289d-8b9b-49eb-ad8e-3dd10d34df7f',
    projectId: 2,
    status: 'crashed',
    healthy: false,
    errors: 1,
    startedAt: '2026-12-21T17:47:13+00:00',
    lastSeenAt: '2026-12-21T17:52:13+00:00',
    duration: 300,
    user: {id: 'cust-4217', email: 'cust-4217@example.com', username: null},
    errorEventCount: 1,
    issueIds: [7],
    conversationIds: [],
    markers: [],
    flags: {new_checkout: 'true'},
    release: 'demo@1.0.0',
    environment: 'production',
    lifecycle: 'session',
    endReason: 'crash',
    replayId: null,
    sdkName: 'sentry.javascript.browser',
    osName: 'macOS',
    browserName: 'Safari',
    country: 'DE',
    mcpSessionId: null,
    mcpClientName: null,
    mcpClientVersion: null,
    parentId: null,
    ...params,
  };
}

function RegressionFixture(params: Partial<SessionRegression> = {}): SessionRegression {
  return {
    id: '45',
    shortId: 'WEB-SHOP-E',
    projectId: 2,
    title: 'Errored',
    subtitle:
      'Errored +7.9 pts in web-shop@2.4.0: 10.1% vs 2.2% over the previous week, driven by browser.name=Safari',
    status: 'ongoing',
    priority: 50,
    firstSeen: '2026-12-22T09:00:00+00:00',
    lastSeen: '2026-12-22T09:00:00+00:00',
    release: 'web-shop@2.4.0',
    split: [{key: 'browser.name', value: 'Safari'}],
    openPeriods: [{start: '2026-12-22T09:00:00+00:00', end: null}],
    ...params,
  };
}

const CHAT_SESSION_ID = 'a1b2c3d4-0000-4000-8000-000000000001';

function renderContent(query: Record<string, string | string[]> = {}) {
  return render(<SessionsContent />, {
    organization,
    initialRouterConfig: {
      route: '/organizations/:orgId/explore/sessions/',
      location: {pathname: `${base}/explore/sessions/`, query},
    },
  });
}

describe('SessionsContent', () => {
  let sessionsRequest: jest.Mock;
  let costsRequest: jest.Mock;

  beforeEach(() => {
    localStorage.clear();
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/agent-health/`,
      body: {
        contents: {classifiers: [], markers: [], monitors: [], widgets: []},
        projects: [],
      },
    });

    sessionsRequest = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/`,
      body: [
        SessionRowFixture(),
        SessionRowFixture({
          sessionId: CHAT_SESSION_ID,
          status: 'ok',
          healthy: true,
          errors: 0,
          errorEventCount: 0,
          issueIds: [],
          user: null,
          lifecycle: 'conversation',
          conversationIds: ['conv-aaaaaaaa-1', 'conv-bbbbbbbb-2', 'conv-cccccccc-3'],
        }),
      ],
    });
    costsRequest = MockApiClient.addMockResponse({
      url: `${base}/events/`,
      match: [MockApiClient.matchQuery({dataset: 'spans'})],
      body: {
        data: [
          {
            // The spans dataset may answer in the undashed form.
            'session.id': CHAT_SESSION_ID.replaceAll('-', ''),
            'sum(gen_ai.cost.total_tokens)': 1.5,
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: `${base}/events/`,
      match: [MockApiClient.matchQuery({dataset: 'sessions'})],
      body: {
        data: [
          {
            [markerRateField('session.status:crashed')]: 0.12,
            [markerRateField('session.status:abnormal')]: 0.01,
            [markerRateField('session.status:errored')]: 0.2,
            [markerRateField('session.status:unhandled')]: 0,
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: `${base}/events-timeseries/`,
      body: {
        timeSeries: [
          TimeSeriesFixture({
            yAxis: 'healthy_rate()',
            meta: {valueType: 'percentage', valueUnit: null, interval: 1_800_000},
          }),
        ],
      },
    });
    MockApiClient.addMockResponse({url: `${base}/trace-items/attributes/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/recent-searches/`, body: []});
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: DEFAULT_HEALTH_MARKERS,
    });
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/regressions/`,
      body: [RegressionFixture()],
    });
    MockApiClient.addMockResponse({url: `${base}/sessions-v2/slos/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/sessions-v2/live/`, statusCode: 404});
  });

  it('lists sessions with their user, conversations and cost', async () => {
    renderContent();

    const rows = await screen.findAllByTestId('sessions-table-row');
    expect(rows).toHaveLength(2);
    expect(sessionsRequest).toHaveBeenCalledWith(
      `${base}/sessions-v2/`,
      expect.objectContaining({query: expect.objectContaining({sort: '-started'})})
    );

    const [crashed, chat] = rows as [HTMLElement, HTMLElement];
    expect(within(crashed).getByText('crashed')).toBeInTheDocument();
    expect(
      within(crashed).getByRole('link', {name: 'cust-4217@example.com'})
    ).toHaveAttribute('href', `${base}/explore/users/cust-4217/`);
    expect(
      within(crashed).getByRole('link', {
        name: 'Session 6361289d-8b9b-49eb-ad8e-3dd10d34df7f',
      })
    ).toHaveAttribute(
      'href',
      `${base}/explore/users/sessions/6361289d-8b9b-49eb-ad8e-3dd10d34df7f/`
    );
    expect(within(crashed).getByRole('link', {name: '1 error, 1 issue'})).toHaveAttribute(
      'href',
      `${base}/issues/7/`
    );

    // Two conversation links, then the rest folded into "+1".
    const conversationLink = within(chat).getByRole('link', {name: 'conv-aaa'});
    expect(conversationLink).toHaveAttribute(
      'href',
      expect.stringContaining(`${base}/explore/agents/conversations/conv-aaaaaaaa-1/`)
    );
    expect(within(chat).getByRole('link', {name: 'conv-bbb'})).toBeInTheDocument();
    expect(within(chat).getByText('+1')).toBeInTheDocument();

    expect(await within(chat).findByText('$1.5')).toBeInTheDocument();
    expect(costsRequest).toHaveBeenCalledWith(
      `${base}/events/`,
      expect.objectContaining({
        query: expect.objectContaining({
          field: ['session.id', 'sum(gen_ai.cost.total_tokens)'],
        }),
      })
    );
  });

  it('shows the default markers first, and the rest behind the marker filter', async () => {
    const saved: HealthMarker = {
      id: '11',
      name: 'Checkout failed',
      query: 'flags.new_checkout:true session.errors:>0',
      kind: 'session',
      projectId: null,
      isDefault: false,
      createdBy: null,
      dateCreated: '2026-12-21T00:00:00Z',
      source: 'saved',
    };
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: [...DEFAULT_HEALTH_MARKERS, saved],
    });
    const {router} = renderContent();

    expect(await screen.findByTestId('health-marker-crashed')).toBeInTheDocument();
    expect(screen.queryByTestId('health-marker-11')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: /Markers/}));
    await userEvent.click(await screen.findByRole('option', {name: /Custom/}));
    expect(router.location.query.markers).toEqual(['default', 'saved']);
    expect(await screen.findByTestId('health-marker-11')).toBeInTheDocument();
  });

  it('shows only the picked kind of marker', async () => {
    const saved: HealthMarker = {
      id: '11',
      name: 'Checkout failed',
      query: 'flags.new_checkout:true session.errors:>0',
      kind: 'session',
      projectId: null,
      isDefault: false,
      createdBy: null,
      dateCreated: '2026-12-21T00:00:00Z',
    };
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: [...DEFAULT_HEALTH_MARKERS, saved],
    });
    renderContent({markers: 'saved'});

    expect(await screen.findByTestId('health-marker-11')).toBeInTheDocument();
    expect(screen.queryByTestId('health-marker-crashed')).not.toBeInTheDocument();
  });

  it('shows the aggregates tab', async () => {
    const aggregates = MockApiClient.addMockResponse({
      url: `${base}/events/`,
      match: [
        MockApiClient.matchQuery({
          dataset: 'sessions',
          referrer: 'api.explore.sessions.aggregates',
        }),
        (_url, options) =>
          Array.isArray(options.query?.field) && options.query.field[0] === 'os.name',
      ],
      body: {
        data: [
          {
            'os.name': 'Linux',
            'count_unique(session.id)': 40,
            'count_unique(user.id)': 12,
            'healthy_rate()': 0.9,
            'healthy_user_rate()': 0.75,
            'crash_free_rate()': 0.96,
          },
        ],
      },
    });
    renderContent({table: 'aggregates', groupBy: 'os.name'});

    const table = await screen.findByTestId('sessions-aggregates-table');
    expect(await within(table).findByText('Linux')).toBeInTheDocument();
    expect(within(table).getByText('40')).toBeInTheDocument();
    expect(within(table).getByText('90%')).toBeInTheDocument();
    expect(aggregates).toHaveBeenCalled();
  });

  it('groups the aggregates by several attributes at once', async () => {
    const aggregates = MockApiClient.addMockResponse({
      url: `${base}/events/`,
      match: [
        MockApiClient.matchQuery({
          dataset: 'sessions',
          referrer: 'api.explore.sessions.aggregates',
        }),
        (_url, options) =>
          Array.isArray(options.query?.field) &&
          options.query.field[0] === 'mcp.client.name' &&
          options.query.field[1] === 'mcp.client.version',
      ],
      body: {
        data: [
          {
            'mcp.client.name': 'claude-code',
            'mcp.client.version': '2.0.0',
            'count_unique(session.id)': 40,
            'count_unique(user.id)': 12,
            'healthy_rate()': 0.9,
            'healthy_user_rate()': 0.75,
            'crash_free_rate()': 0.96,
          },
        ],
      },
    });
    renderContent({
      table: 'aggregates',
      groupBy: ['mcp.client.name', 'mcp.client.version'],
    });

    const table = await screen.findByTestId('sessions-aggregates-table');
    expect(await within(table).findByText('claude-code')).toBeInTheDocument();
    expect(within(table).getByText('2.0.0')).toBeInTheDocument();
    expect(within(table).getByText('40')).toBeInTheDocument();
    expect(aggregates).toHaveBeenCalled();
  });

  it('shows the open regressions as one row, linking to Issues', async () => {
    const twoRegressions = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/regressions/`,
      body: [
        RegressionFixture(),
        RegressionFixture({id: '46', shortId: 'WEB-SHOP-F', title: 'Checkout failed'}),
      ],
    });
    renderContent({live: 'false'});

    const row = await screen.findByTestId('session-regressions');
    expect(within(row).getByText('2 regressions open')).toBeInTheDocument();
    expect(within(row).getByRole('link', {name: 'WEB-SHOP-E: Errored'})).toHaveAttribute(
      'href',
      `${base}/issues/45/`
    );
    expect(within(row).getByRole('button', {name: 'View in Issues'})).toHaveAttribute(
      'href',
      expect.stringContaining(`${base}/issues/`)
    );
    // One row, not a card per regression.
    expect(within(row).queryByText('Checkout failed')).not.toBeInTheDocument();
    expect(twoRegressions).toHaveBeenCalledWith(
      `${base}/sessions-v2/regressions/`,
      expect.objectContaining({query: expect.objectContaining({statsPeriod: '24h'})})
    );
  });

  it('shows nothing about regressions when none is open', async () => {
    MockApiClient.addMockResponse({url: `${base}/sessions-v2/regressions/`, body: []});
    renderContent({live: 'false'});

    expect(await screen.findByTestId('sessions-chart')).toBeInTheDocument();
    expect(screen.queryByTestId('session-regressions')).not.toBeInTheDocument();
  });

  it('keeps SLOs and the agent pack off the page', async () => {
    renderContent({live: 'false'});

    expect(await screen.findByTestId('sessions-chart')).toBeInTheDocument();
    expect(screen.queryByTestId('session-slo-rail')).not.toBeInTheDocument();
    expect(screen.queryByText('AI agent health pack')).not.toBeInTheDocument();
  });
});
