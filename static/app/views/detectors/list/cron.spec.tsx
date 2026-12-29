import fetchMock from 'jest-fetch-mock';
import {CronDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ServiceIncidentFixture} from 'sentry-fixture/serviceIncident';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
  type RouterConfig,
} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ConfigStore} from 'sentry/stores/configStore';
import {StatusPageComponent} from 'sentry/types/system';

import CronDetectorsList from './cron';

describe('CronDetectorsList', () => {
  const organization = OrganizationFixture();

  const initialRouterConfig: RouterConfig = {
    location: {pathname: `/organizations/${organization.slug}/detectors/crons/`},
  };

  beforeEach(() => {
    ConfigStore.set('statuspage', {id: 'sentry', api_host: 'status.sentry.io'});
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/users/1/',
      body: UserFixture(),
    });

    // Mock processing errors endpoint (no errors by default)
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/processing-errors/',
      body: [],
    });

    // Ensure a project is selected for queries
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));

    // Make elements report a non-zero size so timelines compute rollups and fetch,
    // and so the table's container is wide enough for its detail columns.
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
      configurable: true,
      get() {
        return 1600;
      },
    });
    Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
      configurable: true,
      get() {
        return 50;
      },
    });
  });

  afterEach(() => {
    fetchMock.resetMocks();
  });

  it('displays empty state when no cron monitors are found', async () => {
    MockApiClient.addMockResponse({url: '/organizations/org-slug/detectors/', body: []});

    render(<CronDetectorsList />, {organization, initialRouterConfig});

    // Should show text for onboarding state
    expect(await screen.findByText('Monitor Your Cron Jobs')).toBeInTheDocument();
    expect(
      screen.getByText(
        "We'll tell you if your recurring jobs are running on schedule, failing, or succeeding."
      )
    ).toBeInTheDocument();

    // Check that platform buttons exist
    expect(screen.getByLabelText('Create python Monitor')).toBeInTheDocument();
    expect(screen.getByLabelText('Create php Monitor')).toBeInTheDocument();
    expect(screen.getByLabelText('Create node Monitor')).toBeInTheDocument();

    // Check for the special buttons (LinkButton renders as role="button" with aria-label)
    expect(screen.getByRole('button', {name: 'Sentry CLI'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'HTTP (cURL)'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Manual Setup'})).toBeInTheDocument();
  });

  it('loads cron monitors, renders timeline, displays service incidents, and updates on time selection', async () => {
    // Detectors list returns a single cron monitor
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [CronDetectorFixture({name: 'Cron Detector'})],
    });

    // Monitor stats for the cron monitor id "uuid-foo"
    const nowSec = Math.floor(Date.now() / 1000);
    const monitorStatsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/monitors-stats/',
      body: {
        'uuid-foo': [
          [
            nowSec - 3600,
            {
              production: {
                ok: 1,
                error: 0,
                missed: 0,
                timeout: 0,
                in_progress: 0,
                unknown: 0,
              },
            },
          ],
        ],
      },
    });

    const incident = ServiceIncidentFixture({
      id: 'incident-1',
      name: 'Incident',
      status: 'monitoring',
      created_at: new Date(nowSec * 1000 - 3600 * 1000).toISOString(),
      started_at: new Date(nowSec * 1000 - 3600 * 1000).toISOString(),
      updated_at: new Date(nowSec * 1000).toISOString(),
      shortlink: 'http://example.com',
      components: [
        {
          id: StatusPageComponent.US_CRON_MONITORING,
          name: 'Crons',
          created_at: '',
          description: '',
          group: false,
          group_id: '',
          only_show_if_degraded: false,
          page_id: '',
          position: 1,
          showcase: false,
          start_date: '',
          status: 'major_outage',
          updated_at: '',
        },
      ],
      incident_updates: [],
    });

    fetchMock
      .mockResponse(req =>
        Promise.reject(new Error(`Unexpected fetch: ${req.method} ${req.url}`))
      )
      .routeOnce(
        /\/api\/v2\/incidents\.json$/,
        fetchMock.Response(JSON.stringify({incidents: [incident]}), {
          headers: {'Content-Type': 'application/json'},
        })
      );

    const {router} = render(<CronDetectorsList />, {organization, initialRouterConfig});

    // Page header/title and detector row
    expect(await screen.findByText('Cron Monitors')).toBeInTheDocument();
    const row = await screen.findByTestId('detector-list-row');
    expect(row).toBeInTheDocument();

    expect(screen.getByRole('columnheader', {name: /Name/})).toBeInTheDocument();
    expect(screen.getByRole('columnheader', {name: 'Last Issue'})).toBeInTheDocument();
    expect(screen.getByRole('columnheader', {name: 'Assignee'})).toBeInTheDocument();
    expect(screen.getByRole('columnheader', {name: 'Alerts'})).toBeInTheDocument();

    // Name
    expect(within(row).getByText('Cron Detector')).toBeInTheDocument();

    // Environment name
    expect(within(row).getByText('production')).toBeInTheDocument();

    // Should render service incidents overlay
    expect(
      await screen.findByTestId('cron-service-incident-indicator')
    ).toBeInTheDocument();

    // Timeline visualization should render ticks once stats load
    expect(await screen.findAllByTestId('monitor-checkin-tick')).not.toHaveLength(0);
    expect(monitorStatsRequest).toHaveBeenCalled();

    // Time range selector should be present
    const timeTrigger = screen.getByTestId('page-filter-timerange-selector');
    await userEvent.click(timeTrigger);
    await userEvent.click(await screen.findByRole('option', {name: 'Last hour'}));

    // Should update the stats period to 1h
    await waitFor(() => {
      expect(router.location.query.statsPeriod).toBe('1h');
    });

    // Updating stats period should cause the monitor stats request to refetch
    expect(monitorStatsRequest).toHaveBeenCalledTimes(2);
  });

  it('shows check-ins for every environment when the URL has an environment filter', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [CronDetectorFixture({name: 'Cron Detector'})],
    });

    const bucketStart = Math.floor(Date.now() / 1000) - 3600;
    const statsUrl = '/organizations/org-slug/monitors-stats/';
    MockApiClient.addMockResponse({
      url: statsUrl,
      body: {
        'uuid-foo': [
          [
            bucketStart,
            {
              production: {
                ok: 1,
                error: 0,
                missed: 0,
                timeout: 0,
                in_progress: 0,
                unknown: 0,
              },
            },
          ],
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: statsUrl,
      body: {'uuid-foo': [[bucketStart, {}]]},
      match: [MockApiClient.matchQuery({environment: ['other']})],
    });

    render(<CronDetectorsList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/detectors/crons/`,
          query: {environment: 'other'},
        },
      },
    });

    expect(await screen.findByTestId('monitor-checkin-tick')).toBeInTheDocument();
  });
});
