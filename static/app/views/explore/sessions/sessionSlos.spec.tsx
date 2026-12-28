import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DataConditionGroupLogicType} from 'sentry/types/workflowEngine/dataConditions';

import {SessionSlosTables, type SessionSlo} from './sessionSlos';

const organization = OrganizationFixture({features: ['sessions-v2']});
const base = `/organizations/${organization.slug}`;

const SLO: SessionSlo = {
  monitor: {
    id: '42',
    name: 'Checkout healthy',
    type: 'session_health',
    projectId: '4',
    description: null,
    owner: null,
    createdBy: null,
    dateCreated: '2026-12-21T00:00:00Z',
    dateUpdated: '2026-12-21T00:00:00Z',
    enabled: true,
    workflowIds: [],
    lastTriggered: '2026-12-21T00:00:00Z',
    latestGroup: null,
    config: {
      kind: 'slo',
      metric: 'healthy_rate',
      objective: 0.995,
      sloWindowDays: 28,
      groupBy: 'browser.name',
    },
    conditionGroup: {id: '1', logicType: DataConditionGroupLogicType.ANY, conditions: []},
  },
  error: null,
  evaluatedAt: '2026-12-21T00:00:00Z',
  cohorts: [
    {
      cohort: 'Safari',
      sessions: 1200,
      rate: 0.97,
      attainment: 0.97,
      budgetConsumed: 6,
      budgetRemaining: -5,
      burnRates: {'1h': 20, '6h': 8, '3d': null},
      met: false,
    },
    {
      cohort: 'Chrome',
      sessions: 9000,
      rate: 0.998,
      attainment: 0.998,
      budgetConsumed: 0.4,
      budgetRemaining: 0.6,
      burnRates: {'1h': 0.2, '6h': 0.4, '3d': 0.4},
      met: true,
    },
  ],
};

describe('SessionSlosTables', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [4],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
  });

  it('shows each cohort’s attainment, budget and burn rates', async () => {
    const request = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/slos/`,
      body: [SLO],
    });
    render(<SessionSlosTables />, {organization});

    expect(await screen.findByRole('link', {name: 'Checkout healthy'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/monitors/42/`
    );
    expect(request).toHaveBeenCalledWith(
      `${base}/sessions-v2/slos/`,
      expect.objectContaining({query: {project: [4]}})
    );
    expect(
      screen.getByText('SLO: Healthy sessions ≥ 99.5% over 28d, by browser.name')
    ).toBeInTheDocument();
    expect(screen.getByText('Safari')).toBeInTheDocument();
    expect(screen.getByText('Exhausted')).toBeInTheDocument();
    expect(screen.getByText('20.0×')).toBeInTheDocument();
    expect(screen.getByText('60%')).toBeInTheDocument();
  });

  it('links Create SLO to the monitor form, prefilled', async () => {
    MockApiClient.addMockResponse({url: `${base}/sessions-v2/slos/`, body: []});
    render(<SessionSlosTables />, {organization});

    expect(
      await screen.findByText('No session SLOs in these projects yet.')
    ).toBeInTheDocument();
    const href = screen.getByRole('button', {name: 'Create SLO'}).getAttribute('href');
    const url = new URL(href!, 'http://localhost');
    expect(url.pathname).toBe(
      `/organizations/${organization.slug}/monitors/new/settings/`
    );
    expect(url.searchParams.get('detectorType')).toBe('session_health');
    expect(url.searchParams.get('project')).toBe('4');
    expect(JSON.parse(url.searchParams.get('draft')!)).toEqual(
      expect.objectContaining({mode: 'slo', metric: 'healthy_rate', objective: '99.5'})
    );
  });

  it('says when each SLO was last evaluated', async () => {
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/slos/`,
      body: [{...SLO, evaluatedAt: new Date(Date.now() - 5 * 60_000).toISOString()}],
    });
    render(<SessionSlosTables />, {organization});
    expect(await screen.findByText(/Evaluated/)).toHaveTextContent(
      'Evaluated 5 minutes ago'
    );
  });
});
