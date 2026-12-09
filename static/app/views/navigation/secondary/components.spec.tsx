import {GroupSearchViewFixture} from 'sentry-fixture/groupSearchView';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {Navigation} from 'sentry/views/navigation';
import {
  NAVIGATION_SECONDARY_SIDEBAR_DATA_ATTRIBUTE,
  NAVIGATION_SIDEBAR_SECONDARY_WIDTH_LOCAL_STORAGE_KEY,
  SECONDARY_SIDEBAR_WIDTH,
} from 'sentry/views/navigation/constants';
import {SecondaryNavigationContextProvider} from 'sentry/views/navigation/secondaryNavigationContext';

const ALL_AVAILABLE_FEATURES = [
  'insight-modules',
  'discover',
  'discover-basic',
  'discover-query',
  'session-replay-ui',
  'ourlogs-enabled',
  'profiling',
  'visibility-explore-view',
];

function setupMocks() {
  localStorage.clear();
  MockApiClient.clearMockResponses();

  ConfigStore.set('user', UserFixture());
  ConfigStore.set('customerDomain', null);

  MockApiClient.addMockResponse({url: '/organizations/org-slug/broadcasts/', body: []});
  MockApiClient.addMockResponse({url: '/assistant/', body: []});
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/group-search-views/starred/',
    body: [GroupSearchViewFixture({name: 'Starred View 1'})],
  });
  MockApiClient.addMockResponse({url: '/organizations/org-slug/issues-count/', body: {}});
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/explore/all-queries/',
    body: [],
  });
  MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/dashboards/starred/',
    body: [],
  });
}

describe('SecondarySidebar', () => {
  beforeEach(setupMocks);

  it('reserves a leading slot in link layouts', async () => {
    render(
      <SecondaryNavigationContextProvider>
        <Navigation />
      </SecondaryNavigationContextProvider>,
      {
        organization: OrganizationFixture({features: ALL_AVAILABLE_FEATURES}),
        initialRouterConfig: {location: {pathname: '/organizations/org-slug/issues/'}},
      }
    );

    const navigation = within(
      screen.getByRole('navigation', {name: 'Secondary Navigation'})
    );
    const feed = navigation.getByRole('link', {name: 'Feed'});
    const starredView = await navigation.findByRole('link', {name: 'Starred View 1'});
    // Links reserve an icon slot even when they have no icon.
    expect(feed.children).toHaveLength(2);
    // Reorderable links wrap the label and trailing actions after the icon slot.
    expect(starredView.children).toHaveLength(2);
  });

  it('keeps the reorderable list live region outside the secondary navigation', async () => {
    render(
      <SecondaryNavigationContextProvider>
        <Navigation />
      </SecondaryNavigationContextProvider>,
      {
        organization: OrganizationFixture({features: ALL_AVAILABLE_FEATURES}),
        initialRouterConfig: {location: {pathname: '/organizations/org-slug/issues/'}},
      }
    );

    const secondaryNav = screen.getByRole('navigation', {name: 'Secondary Navigation'});
    const starredView = await within(secondaryNav).findByRole('link', {
      name: 'Starred View 1',
    });

    // Drag and drop is only loaded once the list is hovered or focused.
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    await userEvent.hover(starredView);

    const liveRegion = await screen.findByRole('status');
    expect(liveRegion).toHaveAttribute('id', expect.stringMatching(/^DndLiveRegion/));
    expect(secondaryNav).not.toContainElement(liveRegion);
  });

  it('uses the default width when no persisted value is in localStorage', () => {
    render(
      <SecondaryNavigationContextProvider>
        <Navigation />
      </SecondaryNavigationContextProvider>,
      {
        organization: OrganizationFixture({features: ALL_AVAILABLE_FEATURES}),
        initialRouterConfig: {location: {pathname: '/organizations/org-slug/issues/'}},
      }
    );

    const secondaryNav = screen.getByRole('navigation', {name: 'Secondary Navigation'});
    const sidebarContainer = secondaryNav.closest(
      `[${NAVIGATION_SECONDARY_SIDEBAR_DATA_ATTRIBUTE}]`
    );

    expect(sidebarContainer).toBeInTheDocument();
    expect(sidebarContainer).toHaveStyle({width: `${SECONDARY_SIDEBAR_WIDTH}px`});
  });

  it('uses the persisted width from localStorage instead of the default constant', () => {
    const persistedWidth = 300;
    localStorage.setItem(
      NAVIGATION_SIDEBAR_SECONDARY_WIDTH_LOCAL_STORAGE_KEY,
      String(persistedWidth)
    );

    render(
      <SecondaryNavigationContextProvider>
        <Navigation />
      </SecondaryNavigationContextProvider>,
      {
        organization: OrganizationFixture({features: ALL_AVAILABLE_FEATURES}),
        initialRouterConfig: {location: {pathname: '/organizations/org-slug/issues/'}},
      }
    );

    const secondaryNav = screen.getByRole('navigation', {name: 'Secondary Navigation'});
    const sidebarContainer = secondaryNav.closest(
      `[${NAVIGATION_SECONDARY_SIDEBAR_DATA_ATTRIBUTE}]`
    );

    expect(sidebarContainer).toBeInTheDocument();
    expect(sidebarContainer).toHaveStyle({width: `${persistedWidth}px`});
    expect(sidebarContainer).not.toHaveStyle({width: `${SECONDARY_SIDEBAR_WIDTH}px`});
  });
});
