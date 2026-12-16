import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltDashboardId';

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
});
