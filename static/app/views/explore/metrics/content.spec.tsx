import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {act, render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useMaxPickableDays} from 'sentry/utils/useMaxPickableDays';
import {useOrganization} from 'sentry/utils/useOrganization';

import MetricsContent from './content';

jest.mock('./metricsTab', () => ({MetricsTabContent: () => <div>metrics tab</div>}));

jest.mock('sentry/views/insights/common/queries/useOnboardingProject', () => ({
  useOnboardingProject: jest.fn(),
}));

jest.mock('sentry/utils/useMaxPickableDays', () => ({
  ...jest.requireActual('sentry/utils/useMaxPickableDays'),
  useMaxPickableDays: jest.fn(),
}));

describe('MetricsContent', () => {
  const organization = OrganizationFixture();
  const flaggedOrganization = OrganizationFixture({
    features: ['tracemetrics-90-day-range'],
  });

  beforeEach(() => {
    PageFiltersStore.init();
    act(() => ProjectsStore.loadInitialData([ProjectFixture()]));
    OrganizationStore.onUpdate(organization, {replace: true});
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    act(() => {
      OrganizationStore.reset();
      ProjectsStore.reset();
    });
  });

  it('keeps a shared date range when the max pickable days finish loading after mount', async () => {
    const organizationRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    jest
      .mocked(useMaxPickableDays)
      .mockImplementation(() => ({
        maxPickableDays: 30,
        maxUpgradableDays: 30,
        defaultPeriod: '24h',
        isLoading: true,
      }));

    const {rerender} = render(<MetricsContent />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/metrics/`,
          query: {statsPeriod: '90d'},
        },
      },
    });

    await waitFor(() => expect(organizationRequest).toHaveBeenCalled());
    await act(async () => {});

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(PageFiltersStore.getState().isReady).toBe(false);

    jest
      .mocked(useMaxPickableDays)
      .mockImplementation(() => ({
        maxPickableDays: 396,
        maxUpgradableDays: 396,
        defaultPeriod: '24h',
      }));
    rerender(<MetricsContent />);

    expect(await screen.findByText('metrics tab')).toBeInTheDocument();
    await waitFor(() =>
      expect(PageFiltersStore.getState().selection.datetime).toEqual({
        period: '90d',
        start: null,
        end: null,
        utc: null,
      })
    );
  });

  it('keeps a shared date range when the organization finishes loading the range flag after mount', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: flaggedOrganization,
    });
    jest
      .mocked(useMaxPickableDays)
      .mockImplementation(function useFlaggedMaxPickableDays() {
        const days = useOrganization().features.includes('tracemetrics-90-day-range')
          ? 90
          : 30;
        return {maxPickableDays: days, maxUpgradableDays: days, defaultPeriod: '24h'};
      });
    act(() => OrganizationStore.reset());

    const {rerender} = render(
      <OrganizationContext value={organization}>
        <MetricsContent />
      </OrganizationContext>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/explore/metrics/`,
            query: {statsPeriod: '90d'},
          },
        },
      }
    );

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(PageFiltersStore.getState().isReady).toBe(false);

    act(() => OrganizationStore.onUpdate(flaggedOrganization, {replace: true}));
    rerender(
      <OrganizationContext value={flaggedOrganization}>
        <MetricsContent />
      </OrganizationContext>
    );

    expect(await screen.findByText('metrics tab')).toBeInTheDocument();
    await waitFor(() =>
      expect(PageFiltersStore.getState().selection.datetime).toEqual({
        period: '90d',
        start: null,
        end: null,
        utc: null,
      })
    );
  });
});
