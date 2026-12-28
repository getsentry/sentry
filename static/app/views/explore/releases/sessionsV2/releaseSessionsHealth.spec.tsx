import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import type {ReleaseHealthRow} from './api';
import {ReleaseSessionsHealth} from './releaseSessionsHealth';

const organization = OrganizationFixture({features: ['sessions-v2']});

function healthRow(overrides: Partial<ReleaseHealthRow> = {}): ReleaseHealthRow {
  return {
    release: 'web-shop@2.4.0',
    projectId: 4,
    sessions: 369,
    users: 242,
    healthyRate: 0.78,
    crashFreeRate: 0.973,
    healthyUserRate: 0.7,
    crashFreeUserRate: 0.96,
    markers: [
      {id: 'crashed', name: 'Crashed', kind: 'session', rate: 0.027},
      {id: '1', name: 'Checkout failed', kind: 'session', rate: 0.078},
    ],
    classifiers: [
      {attribute: 'user_frustrated', name: 'User frustrated', rate: 0.2, sessions: 20},
    ],
    previous: {
      release: 'web-shop@2.3.1',
      projectId: 4,
      sessions: 1412,
      users: 391,
      healthyRate: 0.972,
      crashFreeRate: 0.994,
      healthyUserRate: 0.95,
      crashFreeUserRate: 0.99,
      markers: [
        {id: 'crashed', name: 'Crashed', kind: 'session', rate: 0.006},
        {id: '1', name: 'Checkout failed', kind: 'session', rate: 0.002},
      ],
      classifiers: [
        {
          attribute: 'user_frustrated',
          name: 'User frustrated',
          rate: 0.029,
          sessions: 35,
        },
      ],
    },
    ...overrides,
  };
}

describe('ReleaseSessionsHealth', () => {
  let healthRequest: jest.Mock;
  let issuesRequest: jest.Mock;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    healthRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions-v2/releases/',
      body: [healthRow()],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions-v2/releases/adoption/',
      body: {
        interval: 3600,
        series: [
          {
            timestamp: 1797890400,
            sessions: 12,
            users: 9,
            projectSessions: 40,
            adoption: 0.3,
          },
        ],
      },
    });
    issuesRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'os.name': 'Linux',
            'count_unique(session.id)': 80,
            'count_unique(user.id)': 60,
            'healthy_rate()': 0.45,
            'crash_free_rate()': 0.95,
            'healthy_user_rate()': 0.4,
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
  });

  function renderHealth() {
    return render(
      <ReleaseSessionsHealth
        version="web-shop@2.4.0"
        projectId={4}
        params={{statsPeriod: '7d', environment: []}}
      />,
      {organization}
    );
  }

  it('shows the rates with their change from the previous release', async () => {
    renderHealth();

    expect(await screen.findByText('78%')).toBeInTheDocument();
    expect(screen.getByText('−19.2 pts')).toBeInTheDocument();
    expect(screen.getByText('web-shop@2.3.1')).toBeInTheDocument();
    expect(healthRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/sessions-v2/releases/',
      expect.objectContaining({
        query: expect.objectContaining({release: ['web-shop@2.4.0'], project: [4]}),
      })
    );
  });

  it('shows marker and classifier rates against the previous release', async () => {
    renderHealth();

    const markers = await screen.findByTestId('release-health-markers');
    expect(within(markers).getByRole('link', {name: 'Checkout failed'})).toHaveAttribute(
      'href',
      expect.stringContaining('marker=1')
    );
    expect(within(markers).getByText('+7.6 pts')).toBeInTheDocument();

    const classifiers = screen.getByTestId('release-classifiers');
    expect(within(classifiers).getByText('User frustrated')).toBeInTheDocument();
    expect(within(classifiers).getByText('20%')).toBeInTheDocument();
    expect(within(classifiers).getByText('+17.1 pts')).toBeInTheDocument();
  });

  it('links to Sessions and Users filtered to the release', async () => {
    renderHealth();

    const sessionsLinks = await screen.findAllByRole('button', {
      name: 'Open in Sessions',
    });
    expect(sessionsLinks[0]).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/sessions/')
    );
    expect(sessionsLinks[0]).toHaveAttribute(
      'href',
      expect.stringContaining(encodeURIComponent('release:web-shop@2.4.0'))
    );
    expect(screen.getByRole('button', {name: 'Open in Users'})).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/users/')
    );
  });

  it("lists the detector's session-health issues for the release", async () => {
    renderHealth();

    expect(
      await screen.findByText(
        'The nightly detector found no session-health regressions here.'
      )
    ).toBeInTheDocument();
    expect(issuesRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/issues/',
      expect.objectContaining({
        query: expect.objectContaining({
          query: 'issue.type:session_health_regression release:web-shop@2.4.0',
          project: '4',
        }),
      })
    );
  });

  it('breaks health down by a session attribute', async () => {
    renderHealth();

    const breakdown = await screen.findByTestId('release-breakdown-table');
    expect(within(breakdown).getByRole('link', {name: 'Linux'})).toHaveAttribute(
      'href',
      expect.stringContaining(encodeURIComponent('os.name:Linux'))
    );
    expect(within(breakdown).getByText('45%')).toBeInTheDocument();
  });

  it('says so when the release has no sessions', async () => {
    healthRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions-v2/releases/',
      body: [],
    });
    renderHealth();

    expect(
      await screen.findByText('No sessions in this release for the period.')
    ).toBeInTheDocument();
  });
});
