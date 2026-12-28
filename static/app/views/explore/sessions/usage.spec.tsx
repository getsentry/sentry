import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import SessionsUsage from './usage';
import type {UsageStats} from './usageApi';

const organization = OrganizationFixture({features: ['sessions-v2']});
const base = `/organizations/${organization.slug}`;

const DAY = 24 * 3600;
const START = 1797800000;

function UsageFixture(): UsageStats {
  return {
    totals: {
      users: 181,
      sessions: 2900,
      newUsers: 21,
      returningUsers: 160,
      newUsersIncomplete: false,
      dailyActiveUsers: 132.4,
      weeklyActiveUsers: 177,
      monthlyActiveUsers: 211,
      stickiness: 0.63,
      cameBackNextWeek: 0.93,
      cameBackNextWeekBase: 172,
    },
    series: [0, 1].map(day => ({
      timestamp: START + day * DAY,
      sessions: 400,
      activeUsers: 140,
      newUsers: 3,
      returningUsers: 137,
      weeklyActiveUsers: 170,
      monthlyActiveUsers: null,
      incomplete: false,
    })),
    retention: [
      {week: START - 21 * DAY, users: 22, retained: [0.64, 0.55, 0.55], incomplete: true},
      {week: START - 14 * DAY, users: 16, retained: [0.56, 0.38], incomplete: false},
    ],
    firstSeenSince: START - 29 * DAY,
    narrowed: false,
  };
}

function mockReads({counters = true}: {counters?: boolean} = {}) {
  MockApiClient.addMockResponse({url: `${base}/recent-searches/`, body: []});
  MockApiClient.addMockResponse({
    url: `${base}/sessions-v2/usage/`,
    body: UsageFixture(),
  });
  MockApiClient.addMockResponse({
    url: `${base}/events-timeseries/`,
    body: {timeSeries: []},
  });
  // The feature attribute probe, the feature table and the mixes.
  MockApiClient.addMockResponse({
    url: `${base}/events/`,
    match: [MockApiClient.matchQuery({dataset: 'sessions'})],
    body: {
      data: [
        {
          'cli.command': 'issue.list',
          'mcp.client.name': null,
          release: '4.10.0',
          'os.name': 'macOS',
          'count_unique(session.id)': 300,
          'count_unique(user.id)': 120,
          'healthy_rate()': 0.89,
          'p50(session.duration)': 1.8,
          'p95(session.duration)': 2.5,
        },
      ],
    },
  });
  MockApiClient.addMockResponse({
    url: `${base}/events/`,
    match: [MockApiClient.matchQuery({dataset: 'tracemetrics'})],
    body: {
      data: counters
        ? [
            {
              'metric.name': 'ui.click',
              element: 'add_to_cart',
              'sum(value)': 4500,
              'count_unique(session.id)': 3000,
              'count_unique(user.id)': 575,
            },
          ]
        : [],
    },
  });
  MockApiClient.addMockResponse({
    url: `${base}/trace-items/attributes/`,
    body: [
      {key: 'element', attributeSource: {source_type: 'user'}},
      {key: 'session.id', attributeSource: {source_type: 'user'}},
      {key: 'release', attributeSource: {source_type: 'sentry'}},
    ],
  });
}

describe('SessionsUsage', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    PageFiltersStore.onInitializeUrlState({
      projects: [16],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: null},
    });
  });

  it('shows active users, new against returning and who came back', async () => {
    mockReads();
    render(<SessionsUsage />, {organization});

    const stats = await screen.findByTestId('usage-stats');
    expect(await screen.findByText('21 / 160')).toBeInTheDocument();
    expect(stats).toHaveTextContent('Daily active users132');
    expect(stats).toHaveTextContent('Weekly active users177');
    expect(stats).toHaveTextContent('Monthly active users211');
    expect(stats).toHaveTextContent('63% stickiness (DAU/MAU)');
    expect(stats).toHaveTextContent('Came back next week93%');
  });

  it('shows weekly retention cohorts', async () => {
    mockReads();
    render(<SessionsUsage />, {organization});

    const table = await screen.findByTestId('usage-retention');
    expect(table).toHaveTextContent('Week 3');
    expect(table).toHaveTextContent('64%');
    expect(table).toHaveTextContent('38%');
  });

  it('shows usage per command with its success rate and duration', async () => {
    mockReads();
    render(<SessionsUsage />, {organization});

    const features = await screen.findByTestId('usage-features');
    expect(await screen.findByRole('link', {name: 'issue.list'})).toBeInTheDocument();
    expect(features).toHaveTextContent('89%');
    expect(features).toHaveTextContent('1.8s');
    expect(features).toHaveTextContent('2.5s');
  });

  it('shows counter metrics by their own attribute, not the shared ones', async () => {
    mockReads();
    render(<SessionsUsage />, {organization});

    const counters = await screen.findByTestId('usage-counters-table');
    expect(counters).toHaveTextContent('element');
    expect(counters).toHaveTextContent('add_to_cart');
    expect(counters).toHaveTextContent('4.5K');
  });

  it('explains how to count clicks when no counter is sent', async () => {
    mockReads({counters: false});
    render(<SessionsUsage />, {organization});

    expect(
      await screen.findByText(/Count anything people do with the SDK’s metrics API/)
    ).toBeInTheDocument();
  });
});
