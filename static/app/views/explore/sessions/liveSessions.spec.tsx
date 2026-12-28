import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';

import {DEFAULT_HEALTH_MARKERS} from './api';
import SessionsContent from './content';
import {sortLiveSessions} from './liveSessions';
import type {LiveSessionRow, LiveSessions} from './types';

const organization = OrganizationFixture({features: ['sessions-v2']});
const base = `/organizations/${organization.slug}`;
const project = ProjectFixture({id: '4', slug: 'web-shop'});

function LiveSessionFixture(params: Partial<LiveSessionRow> = {}): LiveSessionRow {
  return {
    sessionId: '6361289d-8b9b-49eb-ad8e-3dd10d34df7f',
    projectId: 4,
    status: 'ok',
    healthy: false,
    errors: 1,
    startedAt: '2026-12-22T09:50:00+00:00',
    lastSeenAt: '2026-12-22T09:59:30+00:00',
    lastActivityAt: '2026-12-22T09:59:50+00:00',
    erroringNow: true,
    duration: null,
    user: {id: 'cust-4217', email: 'cust-4217@example.com', username: null},
    errorEventCount: 1,
    issueIds: [7],
    conversationIds: [],
    markers: [],
    flags: {},
    release: 'web-shop@2.5.0',
    environment: 'production',
    lifecycle: 'session',
    endReason: null,
    replayId: 'b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0',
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

function LiveFixture(params: Partial<LiveSessions> = {}): LiveSessions {
  return {
    windowMinutes: 5,
    now: '2026-12-22T10:00:00+00:00',
    activeSessions: 2,
    activeUsers: 2,
    erroringSessions: 1,
    recentCrashCount: 1,
    series: [
      [1797933540, 1],
      [1797933600, 2],
    ],
    breakdowns: {
      project: [{value: '4', sessions: 2, erroring: 1, firstSeen: null}],
      release: [
        {
          value: 'web-shop@2.5.0',
          sessions: 1,
          erroring: 1,
          firstSeen: '2026-12-22T09:00:00+00:00',
        },
        {
          value: 'web-shop@2.4.0',
          sessions: 1,
          erroring: 0,
          firstSeen: '2026-12-10T09:00:00+00:00',
        },
      ],
      environment: [{value: 'production', sessions: 2, erroring: 1, firstSeen: null}],
    },
    sessions: [
      LiveSessionFixture(),
      LiveSessionFixture({
        sessionId: 'a1b2c3d4-0000-4000-8000-000000000001',
        errors: 0,
        errorEventCount: 0,
        issueIds: [],
        erroringNow: false,
        healthy: true,
        user: null,
        replayId: null,
        release: 'web-shop@2.4.0',
      }),
    ],
    recentCrashes: [
      LiveSessionFixture({
        sessionId: 'c0ffee00-0000-4000-8000-000000000002',
        status: 'crashed',
        erroringNow: false,
      }),
    ],
    truncated: false,
    ...params,
  };
}

function renderLive(query: Record<string, string> = {}) {
  return render(<SessionsContent />, {
    organization,
    initialRouterConfig: {
      route: '/organizations/:orgId/explore/sessions/',
      location: {pathname: `${base}/explore/sessions/`, query},
    },
  });
}

describe('Live sessions on the Sessions page', () => {
  let liveRequest: jest.Mock;

  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    ProjectsStore.loadInitialData([project]);
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/agent-health/`,
      body: {
        contents: {classifiers: [], markers: [], monitors: [], widgets: []},
        projects: [],
      },
    });
    liveRequest = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/live/`,
      body: LiveFixture(),
    });
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/`,
      body: [LiveSessionFixture({status: 'exited'})],
    });
    MockApiClient.addMockResponse({url: `${base}/sessions-v2/regressions/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/sessions-v2/slos/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/events/`, body: {data: []}});
    MockApiClient.addMockResponse({
      url: `${base}/events-timeseries/`,
      body: {timeSeries: []},
    });
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: DEFAULT_HEALTH_MARKERS,
    });
    MockApiClient.addMockResponse({url: `${base}/trace-items/attributes/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/recent-searches/`, body: []});
  });

  it('leads with what is active now, on the same page as the chart and the table', async () => {
    renderLive();

    expect(await screen.findByTestId('live-active-count')).toHaveTextContent('2');
    expect(screen.getByRole('status', {name: 'Live'})).toBeInTheDocument();
    const live = screen.getByTestId('live-sessions');
    expect(within(live).getByText('web-shop')).toBeInTheDocument();
    // The release first seen within a day of now is new.
    expect(within(live).getAllByText('New')).toHaveLength(1);

    // Sessions erroring right now are set apart, above the rest, with a count.
    expect(
      within(screen.getByTestId('live-erroring')).getByRole('heading', {
        name: 'Erroring now',
      })
    ).toBeInTheDocument();
    const erroring = within(screen.getByTestId('live-erroring-table')).getAllByTestId(
      'live-sessions-row'
    ) as [HTMLElement];
    expect(erroring).toHaveLength(1);
    const [row] = erroring;
    expect(
      within(row).getByRole('link', {
        name: 'Session 6361289d-8b9b-49eb-ad8e-3dd10d34df7f',
      })
    ).toHaveAttribute(
      'href',
      `${base}/explore/users/sessions/6361289d-8b9b-49eb-ad8e-3dd10d34df7f/`
    );
    expect(within(row).getByText('Safari · macOS · DE')).toBeInTheDocument();
    expect(within(row).getByRole('link', {name: 'Replay'})).toHaveAttribute(
      'href',
      `${base}/explore/replays/b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0/`
    );
    expect(within(row).getByRole('link', {name: '1'})).toHaveAttribute(
      'href',
      `${base}/issues/7/`
    );
    expect(within(row).getByText('10.00min')).toBeInTheDocument();

    const [healthy] = within(screen.getByTestId('live-sessions-table')).getAllByTestId(
      'live-sessions-row'
    ) as [HTMLElement];
    expect(within(healthy).getByText('Healthy')).toBeInTheDocument();
    expect(within(healthy).queryByRole('link', {name: 'Replay'})).not.toBeInTheDocument();

    const crashes = screen.getByTestId('live-crashes-table');
    expect(within(crashes).getByText('Crashed')).toBeInTheDocument();

    // The rest of the page is still there.
    expect(screen.getByTestId('sessions-chart')).toBeInTheDocument();
    expect(await screen.findByTestId('sessions-table')).toBeInTheDocument();
  });

  it('passes the window and the query', async () => {
    renderLive({query: 'release:web-shop@2.5.0'});

    expect(await screen.findByTestId('live-active-count')).toBeInTheDocument();
    expect(liveRequest).toHaveBeenLastCalledWith(
      `${base}/sessions-v2/live/`,
      expect.objectContaining({
        query: expect.objectContaining({window: 5, query: 'release:web-shop@2.5.0'}),
      })
    );
    await userEvent.click(screen.getByRole('button', {name: 'Active within 5 minutes'}));
    await userEvent.click(screen.getByRole('option', {name: '15 minutes'}));
    expect(liveRequest).toHaveBeenLastCalledWith(
      `${base}/sessions-v2/live/`,
      expect.objectContaining({query: expect.objectContaining({window: 15})})
    );
  });

  it('pauses refreshing', async () => {
    renderLive();

    expect(await screen.findByTestId('live-active-count')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Pause'}));
    expect(screen.getByRole('status', {name: 'Paused'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Resume'})).toBeInTheDocument();
  });

  it('is calm when nothing is active', async () => {
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/live/`,
      body: LiveFixture({
        activeSessions: 0,
        activeUsers: 0,
        erroringSessions: 0,
        sessions: [],
        recentCrashes: [],
        recentCrashCount: 0,
        breakdowns: {project: [], release: [], environment: []},
      }),
    });
    renderLive();

    expect(await screen.findByText('All quiet right now')).toBeInTheDocument();
    expect(screen.queryByTestId('live-erroring')).not.toBeInTheDocument();
    expect(screen.queryByTestId('live-sessions-table')).not.toBeInTheDocument();
  });

  it('turns off with the switch, and the rest of the page stays', async () => {
    renderLive();

    expect(await screen.findByTestId('live-active-count')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', {name: 'Live'}));
    expect(screen.queryByTestId('live-sessions')).not.toBeInTheDocument();
    expect(await screen.findByTestId('sessions-table')).toBeInTheDocument();
  });

  it('is off for a range that does not end now', async () => {
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {
        period: null,
        start: '2026-12-20T00:00:00',
        end: '2026-12-21T00:00:00',
        utc: true,
      },
    });
    renderLive();

    expect(await screen.findByTestId('sessions-table')).toBeInTheDocument();
    expect(screen.queryByTestId('live-sessions')).not.toBeInTheDocument();
    expect(screen.getByRole('checkbox', {name: 'Live'})).toBeDisabled();
    expect(liveRequest).not.toHaveBeenCalled();
  });

  it('turns live off for the old History mode', async () => {
    const {router} = renderLive({mode: 'history'});

    expect(await screen.findByTestId('sessions-table')).toBeInTheDocument();
    expect(screen.queryByTestId('live-sessions')).not.toBeInTheDocument();
    await waitFor(() => expect(router.location.query.mode).toBeUndefined());
    expect(router.location.query.live).toBe('false');
  });

  it.each(['live', 'slos'])('lands the old %s mode on the one view', async mode => {
    const {router} = renderLive({mode});

    expect(await screen.findByTestId('live-active-count')).toBeInTheDocument();
    await waitFor(() => expect(router.location.query.mode).toBeUndefined());
  });
});

describe('sortLiveSessions', () => {
  it('puts erroring sessions first, then the newest started', () => {
    const sorted = sortLiveSessions([
      LiveSessionFixture({
        sessionId: 'a',
        erroringNow: false,
        startedAt: '2026-12-22T09:00:00Z',
      }),
      LiveSessionFixture({
        sessionId: 'b',
        erroringNow: false,
        startedAt: '2026-12-22T09:30:00Z',
      }),
      LiveSessionFixture({
        sessionId: 'c',
        erroringNow: true,
        startedAt: '2026-12-22T08:00:00Z',
      }),
    ]);
    expect(sorted.map(session => session.sessionId)).toEqual(['c', 'b', 'a']);
  });
});
