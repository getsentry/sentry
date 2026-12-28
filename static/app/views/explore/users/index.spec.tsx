import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DEFAULT_HEALTH_MARKERS} from 'sentry/views/explore/sessions/api';
import type {HealthMarker, SessionRow} from 'sentry/views/explore/sessions/types';
import {TopBar} from 'sentry/views/navigation/topBar';

import UsersIndex from './index';
import type {SessionTelemetry} from './types';
import type {UserDetail, UserListRow, UserStats, UserTimelineEntry} from './usersApi';

const organization = OrganizationFixture({features: ['sessions-v2', 'classifiers-ui']});
const base = `/organizations/${organization.slug}`;

const CRASHED_ID = '6361289d-8b9b-49eb-ad8e-3dd10d34df7f';
const FRUSTRATED_ID = 'a1b2c3d4-0000-4000-8000-000000000001';
const HEALTHY_ID = 'a1b2c3d4-0000-4000-8000-000000000002';
const CONVERSATION_ID = 'conv-1';
const REPLAY_ID = 'f00dfeedf00dfeedf00dfeedf00dfeed';
const TRACE_ID = 'b'.repeat(32);

const CHECKOUT_MARKER: HealthMarker = {
  id: '9',
  name: 'Checkout failed',
  query: 'span.op:checkout span.status:internal_error',
  kind: 'session',
  projectId: null,
  isDefault: false,
  createdBy: null,
  dateCreated: null,
};

function SessionRowFixture(params: Partial<SessionRow> = {}): SessionRow {
  return {
    sessionId: CRASHED_ID,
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
    flags: {},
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

const SESSIONS = [
  SessionRowFixture({
    sessionId: FRUSTRATED_ID,
    status: 'exited',
    healthy: true,
    errors: 0,
    errorEventCount: 0,
    issueIds: [],
    startedAt: '2026-12-21T19:00:00+00:00',
    replayId: REPLAY_ID,
    conversationIds: [CONVERSATION_ID],
  }),
  SessionRowFixture(),
  SessionRowFixture({
    sessionId: HEALTHY_ID,
    status: 'exited',
    healthy: true,
    errors: 0,
    errorEventCount: 0,
    issueIds: [],
    startedAt: '2026-12-21T12:00:00+00:00',
  }),
];

const TELEMETRY: SessionTelemetry = {
  sessionId: FRUSTRATED_ID,
  items: [
    {
      kind: 'session',
      itemId: '1'.repeat(32),
      projectId: 2,
      traceId: FRUSTRATED_ID.replaceAll('-', ''),
      timestamp: '2026-12-21T19:00:00+00:00',
      summary: {'session.status': 'ok', 'session.sequence': 0},
      attributes: null,
    },
    {
      kind: 'span',
      itemId: `${'0'.repeat(16)}aaaaaaaaaaaaaaaa`,
      projectId: 2,
      traceId: TRACE_ID,
      timestamp: '2026-12-21T19:00:30+00:00',
      summary: {op: 'http.client', description: 'POST /pay', status: 'internal_error'},
      attributes: null,
    },
    {
      kind: 'error',
      itemId: '2'.repeat(32),
      projectId: 2,
      traceId: TRACE_ID,
      timestamp: '2026-12-21T19:00:31+00:00',
      summary: {title: 'BadGateway: 502', group_id: 7},
      attributes: null,
    },
    {
      kind: 'span',
      itemId: `${'0'.repeat(16)}bbbbbbbbbbbbbbbb`,
      projectId: 2,
      traceId: TRACE_ID,
      timestamp: '2026-12-21T19:01:00+00:00',
      summary: {
        'gen_ai.tool.name': 'refund_lookup',
        'gen_ai.conversation.id': CONVERSATION_ID,
        status: 'internal_error',
      },
      attributes: null,
    },
    {
      kind: 'log',
      itemId: '3'.repeat(32),
      projectId: 2,
      traceId: TRACE_ID,
      timestamp: '2026-12-21T19:02:00+00:00',
      summary: {body: 'user left checkout', severity_text: 'INFO'},
      attributes: null,
    },
  ],
  counts: {session: 1, span: 2, log: 1, metric: 0, error: 1, enrichment: 0},
  traceIds: [TRACE_ID],
  conversationIds: [CONVERSATION_ID],
  replayIds: [REPLAY_ID],
  issueIds: [7],
  truncated: false,
};

const USER_DETAIL: UserDetail = {
  userId: 'cust-4217',
  sessions: 3,
  unhealthy: 1,
  crashed: 1,
  errored: 1,
  errors: 2,
  issues: [{groupId: 7, title: 'BadGateway: 502', events: 2, lastSeen: null}],
  firstSeen: '2026-12-21T12:00:00+00:00',
  lastSeen: '2026-12-21T19:00:00+00:00',
  isNew: false,
  who: [
    {key: 'user.email', label: 'Email', value: 'cust-4217@example.com', others: 0},
    {key: 'release', label: 'Release', value: 'demo@1.0.0', others: 1},
    {key: 'user.ip', label: 'IP address', value: '127.0.0.1', others: 0},
    {key: 'user.geo.country_code', label: 'Country', value: 'DE', others: 0},
    {key: 'browser.name', label: 'Browser', value: 'Safari', others: 0},
    {key: 'os.name', label: 'OS', value: 'macOS', others: 0},
    {key: 'device.family', label: 'Device', value: 'Mac', others: 0},
  ],
  activity: [{timestamp: 1797900000, users: 3, affected: 1, crashed: 1}],
  interval: 3600,
  markers: [{id: '9', name: 'Checkout failed', sessions: 1}],
};

const TIMELINE: UserTimelineEntry[] = [
  {
    kind: 'error',
    timestamp: '2026-12-21T19:00:31+00:00',
    sessionId: FRUSTRATED_ID,
    title: 'BadGateway: 502',
    detail: null,
    level: 'error',
    groupId: 7,
    status: null,
    replayId: null,
  },
  {
    kind: 'flag',
    timestamp: '2026-12-21T19:00:00+00:00',
    sessionId: FRUSTRATED_ID,
    title: 'new_checkout',
    detail: 'false → true',
    level: null,
    groupId: null,
    status: null,
    replayId: null,
  },
  {
    kind: 'session',
    timestamp: '2026-12-21T17:47:13+00:00',
    sessionId: CRASHED_ID,
    title: 'crashed',
    detail: 'demo@1.0.0',
    level: null,
    groupId: null,
    status: 'crashed',
    replayId: REPLAY_ID,
  },
];

function renderUsers(
  pathname: string,
  route: string,
  query: Record<string, string> = {}
) {
  return render(
    <TopBar.Slot.Provider>
      <TopBar />
      <UsersIndex />
    </TopBar.Slot.Provider>,
    {organization, initialRouterConfig: {route, location: {pathname, query}}}
  );
}

describe('Users page', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: `${base}/projects/`, body: []});
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: [...DEFAULT_HEALTH_MARKERS, CHECKOUT_MARKER],
    });
  });

  describe('list of users', () => {
    const USER: UserListRow = {
      userId: 'cust-4217',
      email: 'cust-4217@example.com',
      username: null,
      sessions: 9,
      unhealthy: 2,
      crashed: 1,
      errored: 2,
      errors: 4,
      issues: 2,
      releases: 2,
      firstSeen: '2026-12-15T10:00:00+00:00',
      lastSeen: '2026-12-21T19:00:00+00:00',
      isNew: true,
      release: 'web-shop@2.4.0',
      environment: 'production',
      country: 'DE',
      os: 'macOS',
      browser: 'Safari',
      device: 'Mac',
      sdk: 'sentry.javascript.browser',
      lifecycle: 'session',
      mcpClient: null,
      markers: [
        {id: 'crashed', name: 'Crashed', sessions: 1},
        {id: '9', name: 'Checkout failed', sessions: 2},
      ],
      activity: [1, 0, 2, 3],
    };
    const STATS: UserStats = {
      users: 588,
      newUsers: 246,
      returningUsers: 342,
      affectedUsers: 100,
      crashedUsers: 16,
      activeNow: 17,
      activeSeries: [{timestamp: 1797900000, users: 17}],
      series: [{timestamp: 1797900000, users: 300, affected: 10, crashed: 2}],
      interval: 14400,
      releases: [
        {
          release: 'web-shop@2.3.1',
          users: 391,
          share: 0.66,
          crashFreeUsers: 0.98,
          healthyUsers: 0.9,
        },
      ],
      narrowed: false,
    };
    let usersRequest: jest.Mock;
    let statsRequest: jest.Mock;

    beforeEach(() => {
      usersRequest = MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/users/`,
        body: [USER],
      });
      statsRequest = MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/users-stats/`,
        body: STATS,
      });
      MockApiClient.addMockResponse({
        url: `${base}/events/`,
        match: [MockApiClient.matchQuery({dataset: 'spans'})],
        body: {data: [{transaction: '/checkout', 'count_unique(session.id)': 4}]},
      });
      MockApiClient.addMockResponse({url: `${base}/trace-items/attributes/`, body: []});
      MockApiClient.addMockResponse({url: `${base}/recent-searches/`, body: []});
    });

    it('shows the user stats, adoption by release and the ranked users', async () => {
      renderUsers(`${base}/explore/users/`, '/organizations/:orgId/explore/users/');

      const stats = await screen.findByTestId('users-stats');
      expect(await within(stats).findByText('588')).toBeInTheDocument();
      expect(within(stats).getByText('17')).toBeInTheDocument();
      expect(within(stats).getByText('Live')).toBeInTheDocument();
      expect(within(stats).getByText('246 / 342')).toBeInTheDocument();
      expect(within(stats).getByText('97.28% crash-free')).toBeInTheDocument();

      expect(
        within(screen.getByTestId('release-adoption')).getByRole('button', {
          name: 'Show users of web-shop@2.3.1',
        })
      ).toBeInTheDocument();

      const table = screen.getByTestId('users-table');
      expect(
        within(table).getByRole('columnheader', {name: 'Problems'})
      ).toBeInTheDocument();
      for (const header of ['Errors', 'Crashes', 'Country', 'Device / client']) {
        expect(
          within(table).queryByRole('columnheader', {name: header})
        ).not.toBeInTheDocument();
      }

      const row = await screen.findByTestId('users-table-row');
      expect(within(row).getByRole('link', {name: 'cust-4217'})).toHaveAttribute(
        'href',
        `${base}/explore/users/cust-4217/`
      );
      expect(within(row).getByText('New')).toBeInTheDocument();
      expect(within(row).getByText('cust-4217@example.com')).toBeInTheDocument();
      expect(within(row).getByText('4 errors')).toBeInTheDocument();
      expect(within(row).getByText('1 crash')).toBeInTheDocument();
      expect(within(row).getByText('2 unhealthy')).toBeInTheDocument();
      // Status markers are counted in the Problems column; others are listed.
      expect(within(row).getByText('Checkout failed ×2')).toBeInTheDocument();
      expect(within(row).queryByText('Crashed')).not.toBeInTheDocument();
      expect(within(row).getByText('web-shop@2.4.0')).toBeInTheDocument();
      expect(within(row).queryByText('DE')).not.toBeInTheDocument();
      expect(within(row).queryByText('Safari · macOS')).not.toBeInTheDocument();
      expect(within(row).getByTestId('user-activity')).toBeInTheDocument();

      expect(usersRequest).toHaveBeenCalledWith(
        `${base}/sessions-v2/users/`,
        expect.objectContaining({query: expect.objectContaining({sort: 'affected'})})
      );
    });

    it('passes the search and sort from the URL to the users and stats', async () => {
      renderUsers(`${base}/explore/users/`, '/organizations/:orgId/explore/users/', {
        query: 'error.type:TypeError crashed:>0',
        sort: 'errors',
      });

      await screen.findByTestId('users-table-row');
      expect(usersRequest).toHaveBeenCalledWith(
        `${base}/sessions-v2/users/`,
        expect.objectContaining({
          query: expect.objectContaining({
            query: 'error.type:TypeError crashed:>0',
            sort: 'errors',
          }),
        })
      );
      expect(statsRequest).toHaveBeenCalledWith(
        `${base}/sessions-v2/users-stats/`,
        expect.objectContaining({
          query: expect.objectContaining({query: 'error.type:TypeError crashed:>0'}),
        })
      );
      expect(screen.getByRole('button', {name: 'Sort: Most errors'})).toBeInTheDocument();
    });

    it('keeps crash sorting for the combined Problems column', async () => {
      renderUsers(`${base}/explore/users/`, '/organizations/:orgId/explore/users/', {
        sort: 'crashed',
      });

      await screen.findByTestId('users-table-row');
      expect(usersRequest).toHaveBeenCalledWith(
        `${base}/sessions-v2/users/`,
        expect.objectContaining({query: expect.objectContaining({sort: 'crashed'})})
      );
      expect(
        screen.getByRole('button', {name: 'Sort: Most crashes'})
      ).toBeInTheDocument();
    });

    it('narrows to a release from the adoption table', async () => {
      renderUsers(`${base}/explore/users/`, '/organizations/:orgId/explore/users/');

      await userEvent.click(
        await screen.findByRole('button', {name: 'Show users of web-shop@2.3.1'})
      );

      await waitFor(() =>
        expect(usersRequest).toHaveBeenLastCalledWith(
          `${base}/sessions-v2/users/`,
          expect.objectContaining({
            query: expect.objectContaining({query: 'release:web-shop@2.3.1'}),
          })
        )
      );
    });

    it('narrows the users to sessions that visited a route', async () => {
      MockApiClient.addMockResponse({
        url: `${base}/events/`,
        match: [MockApiClient.matchQuery({referrer: 'api.explore.users.route-sessions'})],
        body: {data: [{'session.id': CRASHED_ID.replaceAll('-', ''), 'count()': 3}]},
      });

      renderUsers(`${base}/explore/users/`, '/organizations/:orgId/explore/users/', {
        route: '/checkout',
      });

      await waitFor(() =>
        expect(usersRequest).toHaveBeenCalledWith(
          `${base}/sessions-v2/users/`,
          expect.objectContaining({
            query: expect.objectContaining({
              query: `session.id:[${CRASHED_ID.replaceAll('-', '')}]`,
            }),
          })
        )
      );
    });

    it('expands a user into their latest and most problematic sessions', async () => {
      const userSessions = MockApiClient.addMockResponse({
        url: `${base}/users/cust-4217/sessions/`,
        body: SESSIONS.map(session =>
          session.sessionId === CRASHED_ID ? {...session, markers: ['9']} : session
        ),
      });

      renderUsers(`${base}/explore/users/`, '/organizations/:orgId/explore/users/');

      await userEvent.click(
        await screen.findByRole('button', {name: 'Show sessions of cust-4217'})
      );

      expect(await screen.findByText('Latest sessions')).toBeInTheDocument();
      expect(screen.getByText('Most problematic')).toBeInTheDocument();
      const attributes = screen.getByTestId('user-preview-attributes');
      expect(within(attributes).getByText('DE')).toBeInTheDocument();
      expect(within(attributes).getByText('Safari · macOS')).toBeInTheDocument();
      const previews = await screen.findAllByTestId('user-session-preview');
      // Three latest and three problem sessions, from the mocked response.
      expect(previews).toHaveLength(6);
      // The worst session first among the problems: the crashed one, with its marker.
      const worst = previews[3]!;
      expect(within(worst).getByText('Crashed')).toBeInTheDocument();
      expect(within(worst).getByText('Checkout failed')).toBeInTheDocument();
      expect(
        within(worst).getByRole('link', {
          name: `Open timeline of session ${CRASHED_ID.slice(0, 8)}`,
        })
      ).toHaveAttribute('href', `${base}/explore/users/sessions/${CRASHED_ID}/`);
      // The session with a replay links to it.
      expect(
        screen.getAllByRole('link', {
          name: `Open replay of session ${FRUSTRATED_ID.slice(0, 8)}`,
        })[0]
      ).toHaveAttribute('href', `${base}/explore/replays/${REPLAY_ID}/`);
      expect(userSessions).toHaveBeenCalledWith(
        `${base}/users/cust-4217/sessions/`,
        expect.objectContaining({
          query: expect.objectContaining({
            query:
              '(session.status:[errored,crashed,abnormal,unhandled] OR session.errors:>0)',
          }),
        })
      );
    });
  });

  describe("a user's sessions", () => {
    let sessionsRequest: jest.Mock;

    beforeEach(() => {
      sessionsRequest = MockApiClient.addMockResponse({
        url: `${base}/users/cust-4217/sessions/`,
        body: SESSIONS,
      });
      MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/users/cust-4217/`,
        body: USER_DETAIL,
      });
      MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/users/cust-4217/timeline/`,
        body: {entries: TIMELINE},
      });
      MockApiClient.addMockResponse({
        url: `${base}/events/`,
        match: [MockApiClient.matchQuery({dataset: 'sessions'})],
        body: {
          data: [
            {
              'session.id': CRASHED_ID.replaceAll('-', ''),
              'count_unique_if(`span.op:checkout span.status:internal_error`,session.id)': 1,
            },
          ],
        },
      });
      MockApiClient.addMockResponse({
        url: `${base}/events/`,
        match: [MockApiClient.matchQuery({dataset: 'spans'})],
        body: {data: [{transaction: '/checkout', 'count_unique(session.id)': 2}]},
      });
      MockApiClient.addMockResponse({
        url: `${base}/replays/`,
        body: {data: [{id: REPLAY_ID, count_rage_clicks: 3}]},
      });
      MockApiClient.addMockResponse({
        url: `${base}/agents/conversations/`,
        body: [
          {
            conversationId: CONVERSATION_ID,
            classifiers: [
              {
                classifierId: 'frustrated',
                name: 'User frustrated',
                label: 'true',
                outputType: 'binary',
                resultAttribute: 'sentry.enrichment.frustrated',
              },
            ],
          },
        ],
      });
    });

    it('lists sessions newest first, each with its flags', async () => {
      renderUsers(
        `${base}/explore/users/cust-4217/`,
        '/organizations/:orgId/explore/users/:userId/'
      );

      expect(await screen.findByText('User cust-4217')).toBeInTheDocument();
      const rows = await screen.findAllByTestId('user-session-row');
      expect(rows).toHaveLength(3);

      // Rage clicks from the replay and the conversation's classifier hit.
      expect(await within(rows[0]!).findByText('3 rage clicks')).toBeInTheDocument();
      expect(await within(rows[0]!).findByText('User frustrated')).toBeInTheDocument();
      // The crash, and a marker that matched this session only.
      expect(within(rows[1]!).getByText('Crashed')).toBeInTheDocument();
      expect(await within(rows[1]!).findByText('Checkout failed')).toBeInTheDocument();
      expect(within(rows[2]!).getByText('Healthy')).toBeInTheDocument();

      expect(
        within(rows[1]!).getByRole('link', {name: `Session ${CRASHED_ID}`})
      ).toHaveAttribute('href', `${base}/explore/users/sessions/${CRASHED_ID}/`);
      expect(sessionsRequest).toHaveBeenCalledWith(
        `${base}/users/cust-4217/sessions/`,
        expect.objectContaining({query: expect.objectContaining({sort: '-started'})})
      );
    });

    it('shows only flagged sessions when asked', async () => {
      renderUsers(
        `${base}/explore/users/cust-4217/`,
        '/organizations/:orgId/explore/users/:userId/',
        {flagged: 'true'}
      );

      await waitFor(() =>
        expect(screen.getAllByTestId('user-session-row')).toHaveLength(2)
      );
      expect(screen.getByText('2 of 3 sessions flagged')).toBeInTheDocument();
    });

    it('expands a session into its telemetry', async () => {
      MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/${FRUSTRATED_ID}/telemetry/`,
        body: TELEMETRY,
      });
      renderUsers(
        `${base}/explore/users/cust-4217/`,
        '/organizations/:orgId/explore/users/:userId/'
      );

      const [firstRow] = await screen.findAllByTestId('user-session-row');
      await userEvent.click(
        within(firstRow!).getByRole('button', {name: 'Show session telemetry'})
      );

      const timeline = await screen.findByTestId('session-timeline');
      expect(within(timeline).getAllByTestId('session-timeline-item')).toHaveLength(5);
      expect(
        within(timeline).getByRole('button', {name: 'Open Session'})
      ).toHaveAttribute('href', `${base}/explore/users/sessions/${FRUSTRATED_ID}/`);
    });

    it('shows who the user is and their headline numbers', async () => {
      renderUsers(
        `${base}/explore/users/cust-4217/`,
        '/organizations/:orgId/explore/users/:userId/'
      );

      const who = await screen.findByTestId('user-who');
      expect(await within(who).findByText('cust-4217@example.com')).toBeInTheDocument();
      expect(within(who).getByText('127.0.0.1')).toBeInTheDocument();
      expect(within(who).getByText('DE')).toBeInTheDocument();
      expect(within(who).getByText('Safari')).toBeInTheDocument();
      expect(within(who).getByText('macOS')).toBeInTheDocument();
      expect(within(who).getByText('Mac')).toBeInTheDocument();
      expect(within(who).getByText('+1 more')).toBeInTheDocument();

      const headline = screen.getByTestId('user-headline');
      expect(
        within(headline).getByText('Checkout failed · 1 session')
      ).toBeInTheDocument();
    });

    it('shows the timeline of sessions, errors and flag changes', async () => {
      renderUsers(
        `${base}/explore/users/cust-4217/`,
        '/organizations/:orgId/explore/users/:userId/',
        {tab: 'timeline'}
      );

      const timeline = await screen.findByTestId('user-timeline');
      expect(await within(timeline).findByText('BadGateway: 502')).toBeInTheDocument();
      expect(within(timeline).getByText('Flag new_checkout')).toBeInTheDocument();
      expect(within(timeline).getByText('false → true')).toBeInTheDocument();
      expect(within(timeline).getByText('Crashed session')).toBeInTheDocument();
      expect(within(timeline).getByRole('link', {name: 'Issue'})).toHaveAttribute(
        'href',
        `${base}/issues/7/`
      );
      expect(within(timeline).getByRole('button', {name: 'Replay'})).toHaveAttribute(
        'href',
        `${base}/explore/replays/${REPLAY_ID}/`
      );
    });

    it('lists the issues the user hit', async () => {
      renderUsers(
        `${base}/explore/users/cust-4217/`,
        '/organizations/:orgId/explore/users/:userId/',
        {tab: 'issues'}
      );

      const issues = await screen.findByTestId('user-issues');
      expect(
        await within(issues).findByRole('link', {name: 'BadGateway: 502'})
      ).toHaveAttribute('href', `${base}/issues/7/`);
    });
  });

  describe('session telemetry', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({url: `${base}/sessions-v2/`, body: [SESSIONS[0]]});
      MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/${FRUSTRATED_ID}/telemetry/`,
        body: TELEMETRY,
      });
      MockApiClient.addMockResponse({url: `${base}/events/`, body: {data: []}});
      MockApiClient.addMockResponse({
        url: `${base}/replays/`,
        body: {data: [{id: REPLAY_ID, count_rage_clicks: 0}]},
      });
      MockApiClient.addMockResponse({url: `${base}/agents/conversations/`, body: []});
    });

    it('shows the timeline with links to the trace, replay, conversation and issue', async () => {
      renderUsers(
        `${base}/explore/users/sessions/${FRUSTRATED_ID}/`,
        '/organizations/:orgId/explore/users/sessions/:sessionId/'
      );

      const timeline = await screen.findByTestId('session-timeline');
      const items = within(timeline).getAllByTestId('session-timeline-item');
      expect(items.map(item => item.textContent)).toEqual([
        expect.stringContaining('Session ok'),
        expect.stringContaining('http.client · POST /pay'),
        expect.stringContaining('BadGateway: 502'),
        expect.stringContaining('Tool call refund_lookup'),
        expect.stringContaining('user left checkout'),
      ]);
      expect(within(items[1]!).getByText('+00:30')).toBeInTheDocument();

      expect(within(timeline).getByRole('button', {name: 'Open Trace'})).toHaveAttribute(
        'href',
        expect.stringContaining(`/explore/traces/trace/${TRACE_ID}/`)
      );
      expect(within(timeline).getByRole('button', {name: 'Open Replay'})).toHaveAttribute(
        'href',
        `${base}/explore/replays/${REPLAY_ID}/`
      );
      expect(
        within(timeline).getByRole('button', {name: 'Open Conversation'})
      ).toHaveAttribute(
        'href',
        expect.stringContaining(`/explore/agents/conversations/${CONVERSATION_ID}/`)
      );
      expect(within(items[2]!).getByRole('link')).toHaveAttribute(
        'href',
        `${base}/issues/7/`
      );
      // A span links to itself in the trace.
      expect(within(items[1]!).getByRole('link')).toHaveAttribute(
        'href',
        expect.stringContaining('node=span-aaaaaaaaaaaaaaaa')
      );

      // The breadcrumbs lead back to the session's user.
      const [topBar] = screen.getAllByRole('banner');
      expect(within(topBar!).getByRole('link', {name: 'cust-4217'})).toHaveAttribute(
        'href',
        `${base}/explore/users/cust-4217/`
      );
    });

    it('narrows the timeline to problems', async () => {
      renderUsers(
        `${base}/explore/users/sessions/${FRUSTRATED_ID}/`,
        '/organizations/:orgId/explore/users/sessions/:sessionId/'
      );

      const timeline = await screen.findByTestId('session-timeline');
      await userEvent.click(within(timeline).getByRole('radio', {name: 'Problems (3)'}));
      expect(within(timeline).getAllByTestId('session-timeline-item')).toHaveLength(3);

      await userEvent.click(within(timeline).getByRole('radio', {name: 'Log (1)'}));
      expect(
        within(timeline).getByText('Nothing of this kind in the session.')
      ).toBeInTheDocument();
    });

    it('says so when nothing carries the session id', async () => {
      MockApiClient.addMockResponse({
        url: `${base}/sessions-v2/${HEALTHY_ID}/telemetry/`,
        statusCode: 404,
        body: {},
      });
      renderUsers(
        `${base}/explore/users/sessions/${HEALTHY_ID}/`,
        '/organizations/:orgId/explore/users/sessions/:sessionId/'
      );

      expect(
        await screen.findByText(
          'No telemetry carries this session id in the selected range.'
        )
      ).toBeInTheDocument();
    });
  });

  it('asks for access without the sessions-v2 feature', async () => {
    render(<UsersIndex />, {
      organization: OrganizationFixture({features: []}),
      initialRouterConfig: {
        route: '/organizations/:orgId/explore/users/',
        location: {pathname: `${base}/explore/users/`},
      },
    });
    expect(
      await screen.findByText("You don't have access to this feature")
    ).toBeInTheDocument();
  });
});
