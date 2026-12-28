import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {act, render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {useMaxPickableDays} from 'sentry/utils/useMaxPickableDays';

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

  beforeEach(() => {
    PageFiltersStore.init();
    act(() => ProjectsStore.loadInitialData([ProjectFixture()]));
  });

  afterEach(() => {
    act(() => ProjectsStore.reset());
  });

  it('keeps a shared date range when the max pickable days finish loading after mount', async () => {
    jest
      .mocked(useMaxPickableDays)
      .mockImplementation(() => ({
        maxPickableDays: 90,
        maxUpgradableDays: 90,
        defaultPeriod: '24h',
        isLoading: true,
      }));

    const {rerender} = render(<MetricsContent />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/metrics/`,
          query: {statsPeriod: '180d'},
        },
      },
    });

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
        period: '180d',
        start: null,
        end: null,
        utc: null,
      })
    );
  });
});
