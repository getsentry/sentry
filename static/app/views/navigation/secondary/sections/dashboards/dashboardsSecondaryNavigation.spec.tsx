import {DashboardListItemFixture} from 'sentry-fixture/dashboard';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {fireEvent, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import type {Organization} from 'sentry/types/organization';
import {SecondaryNavigationContextProvider} from 'sentry/views/navigation/secondaryNavigationContext';

import {DashboardsSecondaryNavigation} from './dashboardsSecondaryNavigation';

const VIEWPORT_HEIGHT = 340;
const PAGE_SIZE = 20;

function mockStarredPage(page: number, {hasNext}: {hasNext: boolean}) {
  const cursor = page === 0 ? undefined : `0:${page * PAGE_SIZE}:0`;
  return MockApiClient.addMockResponse({
    url: '/organizations/org-slug/dashboards/starred/',
    body: Array.from({length: PAGE_SIZE}, (_, i) => {
      const id = String(page * PAGE_SIZE + i + 1);
      return DashboardListItemFixture({id, title: `Dashboard ${id}`});
    }),
    headers: {
      Link: `<http://localhost/>; rel="next"; results="${hasNext}"; cursor="0:${(page + 1) * PAGE_SIZE}:0"`,
    },
    match: [(_url, options) => options.query?.cursor === cursor],
  });
}

// Jest stubs computed styles, so the list resolves the document as its scroller.
function scrollToEnd() {
  fireEvent.scroll(document.documentElement, {target: {scrollTop: 100_000}});
}

describe('DashboardsSecondaryNavigation', () => {
  let organization: Organization;

  beforeEach(() => {
    // jsdom does no layout, so the virtualized list would render no rows.
    jest
      .spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockReturnValue(VIEWPORT_HEIGHT);

    organization = OrganizationFixture({
      features: ['dashboards-prebuilt-insights-dashboards'],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/group-search-views/starred/',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/dashboards/starred/`,
      body: [
        DashboardListItemFixture({id: '9999', title: 'Dashboard 9999'}),
        DashboardListItemFixture({id: '1', title: 'Dashboard 1'}),
      ],
    });
  });

  afterEach(() => {
    document.documentElement.scrollTop = 0;
    jest.restoreAllMocks();
  });

  it('should render dashboards in order of response', async () => {
    render(
      <SecondaryNavigationContextProvider>
        <DashboardsSecondaryNavigation />
      </SecondaryNavigationContextProvider>,
      {organization}
    );

    expect(await screen.findByText('Dashboard 9999')).toBeInTheDocument();

    expect(screen.getAllByRole('link').map(el => el.textContent)).toEqual([
      'All Dashboards',
      'Sentry Built',
      'Custom Dashboards',
      'Dashboard 9999',
      'Dashboard 1',
    ]);
  });

  it('links the Custom Dashboards tab to the custom-only filter', async () => {
    render(
      <SecondaryNavigationContextProvider>
        <DashboardsSecondaryNavigation />
      </SecondaryNavigationContextProvider>,
      {organization}
    );

    expect(await screen.findByRole('link', {name: 'Custom Dashboards'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/dashboards/?filter=excludePrebuilt'
    );
  });

  it('only renders the All Dashboards tab without prebuilt dashboards', async () => {
    render(
      <SecondaryNavigationContextProvider>
        <DashboardsSecondaryNavigation />
      </SecondaryNavigationContextProvider>,
      {organization: OrganizationFixture()}
    );

    expect(await screen.findByRole('link', {name: 'All Dashboards'})).toBeInTheDocument();
    expect(
      screen.queryByRole('link', {name: 'Custom Dashboards'})
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('link', {name: 'Sentry Built'})).not.toBeInTheDocument();
  });

  it('renders a reorderable starred list', async () => {
    render(
      <SecondaryNavigationContextProvider>
        <DashboardsSecondaryNavigation />
      </SecondaryNavigationContextProvider>,
      {organization}
    );

    expect(await screen.findByText('Dashboard 9999')).toBeInTheDocument();
    expect(screen.getByText('Dashboard 1')).toBeInTheDocument();
    expect(screen.getAllByRole('button', {name: 'Drag to reorder'})).toHaveLength(2);
  });

  it('loads the next page when the end of the starred list scrolls into view', async () => {
    mockStarredPage(0, {hasNext: true});
    const secondPage = mockStarredPage(1, {hasNext: false});

    render(
      <SecondaryNavigationContextProvider>
        <DashboardsSecondaryNavigation />
      </SecondaryNavigationContextProvider>,
      {organization}
    );

    expect(await screen.findByRole('link', {name: 'Dashboard 1'})).toBeInTheDocument();
    // Only the rows near the viewport render.
    expect(screen.queryByRole('link', {name: 'Dashboard 20'})).not.toBeInTheDocument();
    expect(secondPage).not.toHaveBeenCalled();

    scrollToEnd();
    expect(await screen.findByRole('link', {name: 'Dashboard 40'})).toBeInTheDocument();
    expect(secondPage).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('link', {name: 'Dashboard 1'})).not.toBeInTheDocument();
  });

  it('offers a retry when the next page fails to load', async () => {
    mockStarredPage(0, {hasNext: true});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/starred/',
      statusCode: 500,
      match: [MockApiClient.matchQuery({cursor: '0:20:0'})],
    });

    render(
      <SecondaryNavigationContextProvider>
        <DashboardsSecondaryNavigation />
      </SecondaryNavigationContextProvider>,
      {organization}
    );

    expect(await screen.findByRole('link', {name: 'Dashboard 1'})).toBeInTheDocument();
    scrollToEnd();
    const retry = await screen.findByRole('button', {
      name: 'Unable to load more. Retry?',
    });

    mockStarredPage(1, {hasNext: false});
    await userEvent.click(retry);
    scrollToEnd();
    expect(await screen.findByRole('link', {name: 'Dashboard 40'})).toBeInTheDocument();
  });
});
