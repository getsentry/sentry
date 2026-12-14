import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltConfigs';

import {PrebuiltDashboardOnboardingGate} from './prebuiltDashboardOnboardingGate';

describe('PrebuiltDashboardOnboardingGate', () => {
  const metricsOrganization = OrganizationFixture({
    features: ['dashboards-web-vitals-trace-metrics'],
  });

  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
  });

  it('shows the web vital metrics onboarding without pageloads or trace metrics', async () => {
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

    expect(
      await screen.findByRole('heading', {name: 'Monitor Web Vitals'})
    ).toBeInTheDocument();
    expect(screen.queryByText('Dashboard Content')).not.toBeInTheDocument();
  });

  it('shows the web vital metrics dashboard when a project has trace metrics', async () => {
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

  it('shows the web vital metrics dashboard when a project has pageloads', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({
        firstTransactionEvent: true,
        hasInsightsVitals: true,
        hasTraceMetrics: false,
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

  it('keeps the spans onboarding on the spans web vitals dashboard', async () => {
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

    expect(
      await screen.findByText(
        'Finally answer, is this page slow for everyone or just me?'
      )
    ).toBeInTheDocument();
    expect(screen.queryByText('Dashboard Content')).not.toBeInTheDocument();
  });
});
