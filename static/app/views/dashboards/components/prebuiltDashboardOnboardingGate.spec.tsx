import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltConfigs';

import {PrebuiltDashboardOnboardingGate} from './prebuiltDashboardOnboardingGate';

const ONBOARDING_HEADING = 'Finally answer, is this page slow for everyone or just me?';

describe('PrebuiltDashboardOnboardingGate', () => {
  const metricsOrganization = OrganizationFixture({
    features: ['dashboards-web-vitals-trace-metrics'],
  });

  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
  });

  it('skips onboarding on the web vital metrics dashboard when a project has trace metrics', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({
        firstTransactionEvent: false,
        hasInsightsVitals: false,
        hasTraceMetrics: true,
      }),
    ]);

    render(
      <PrebuiltDashboardOnboardingGate prebuiltId={PrebuiltDashboardId.WEB_VITALS}>
        <div>Dashboard Content</div>
      </PrebuiltDashboardOnboardingGate>,
      {organization: metricsOrganization}
    );

    expect(await screen.findByText('Dashboard Content')).toBeInTheDocument();
  });

  it('shows onboarding on the web vital metrics dashboard without pageloads or trace metrics', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({
        firstTransactionEvent: true,
        hasInsightsVitals: false,
        hasTraceMetrics: false,
      }),
    ]);

    render(
      <PrebuiltDashboardOnboardingGate prebuiltId={PrebuiltDashboardId.WEB_VITALS}>
        <div>Dashboard Content</div>
      </PrebuiltDashboardOnboardingGate>,
      {organization: metricsOrganization}
    );

    expect(await screen.findByText(ONBOARDING_HEADING)).toBeInTheDocument();
    expect(screen.queryByText('Dashboard Content')).not.toBeInTheDocument();
  });

  it('ignores trace metrics on the spans web vitals dashboard', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({
        firstTransactionEvent: true,
        hasInsightsVitals: false,
        hasTraceMetrics: true,
      }),
    ]);

    render(
      <PrebuiltDashboardOnboardingGate prebuiltId={PrebuiltDashboardId.WEB_VITALS}>
        <div>Dashboard Content</div>
      </PrebuiltDashboardOnboardingGate>,
      {organization: OrganizationFixture()}
    );

    expect(await screen.findByText(ONBOARDING_HEADING)).toBeInTheDocument();
    expect(screen.queryByText('Dashboard Content')).not.toBeInTheDocument();
  });

  it.each([
    {
      features: ['agent-handoff-empty-states-agent-tracing'],
      heading: 'Agent Tracing in Sentry',
    },
    {features: [], heading: 'Monitor AI Agents'},
  ])(
    'shows the $heading onboarding on the AI Agents dashboard without agent spans',
    async ({features, heading}) => {
      const organization = OrganizationFixture({features});
      const project = ProjectFixture({
        platform: 'node',
        hasInsightsAgentMonitoring: false,
      });
      ProjectsStore.loadInitialData([project]);
      PageFiltersStore.onInitializeUrlState(
        PageFiltersFixture({projects: [Number(project.id)]})
      );
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data: []},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/keys/`,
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

      render(
        <PrebuiltDashboardOnboardingGate
          prebuiltId={PrebuiltDashboardId.AI_AGENTS_OVERVIEW}
        >
          <div>Dashboard Content</div>
        </PrebuiltDashboardOnboardingGate>,
        {organization}
      );

      expect(await screen.findByText(heading)).toBeInTheDocument();
      expect(screen.queryByText('Dashboard Content')).not.toBeInTheDocument();
    }
  );
});
