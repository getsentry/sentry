import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderHookWithProviders,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import {
  NavigationTour,
  NavigationTourProvider,
  useIsNavigationTourActive,
  useNavigationTour,
} from './navigationTour';
import {PrimaryNavigationContextProvider} from './primaryNavigationContext';

describe('NavigationTourProvider', () => {
  afterEach(() => {
    ConfigStore.set('customerDomain', null);
  });

  it('opens tour destinations with their search params on a customer domain', async () => {
    MockApiClient.addMockResponse({url: '/assistant/', body: []});
    MockApiClient.addMockResponse({url: '/assistant/', method: 'PUT'});
    ConfigStore.set('customerDomain', {
      subdomain: 'org-slug',
      organizationUrl: 'https://org-slug.sentry.io',
      sentryUrl: 'https://sentry.io',
    });

    function TourSteps() {
      const {setStep} = useNavigationTour();
      return (
        <div>
          <button onClick={() => setStep(NavigationTour.INSIGHTS)}>Insights</button>
          <button onClick={() => setStep(NavigationTour.SETTINGS)}>Settings</button>
        </div>
      );
    }

    const {router} = render(
      <PrimaryNavigationContextProvider>
        <NavigationTourProvider>
          <TourSteps />
        </NavigationTourProvider>
      </PrimaryNavigationContextProvider>,
      {
        organization: OrganizationFixture({
          features: ['dashboards-prebuilt-insights-dashboards'],
        }),
        initialRouterConfig: {location: {pathname: '/issues/'}},
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Insights'}));
    expect(router.location.pathname).toBe('/dashboards/');
    expect(router.location.search).toBe(
      '?filter=onlyPrebuilt&referrer=nav-tour&sort=mostPopular'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Settings'}));
    expect(router.location.pathname).toBe('/settings/organization/');
    expect(router.location.search).toBe('?referrer=nav-tour');
  });
});

describe('useIsNavigationTourActive', () => {
  it('requires exactly one navigation tour referrer', async () => {
    const pathname = '/organizations/org-slug/explore/traces/';
    const {result, router} = renderHookWithProviders(useIsNavigationTourActive, {
      initialRouterConfig: {location: {pathname}},
    });
    expect(result.current).toBe(false);

    router.navigate(`${pathname}?referrer=nav-tour`);
    await waitFor(() => expect(result.current).toBe(true));

    router.navigate(`${pathname}?referrer=nav-tour&referrer=other`);
    await waitFor(() => expect(result.current).toBe(false));
  });
});
