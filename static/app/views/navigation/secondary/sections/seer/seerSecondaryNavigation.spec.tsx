import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import {Navigation} from 'sentry/views/navigation';
import {PrimaryNavigationContextProvider} from 'sentry/views/navigation/primaryNavigationContext';

describe('SeerSecondaryNavigation', () => {
  const organization = OrganizationFixture({
    features: ['investigations'],
    openMembership: true,
  });

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/group-search-views/starred/',
      body: [],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/starred/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/explore/all-queries/',
      body: [],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/broadcasts/', body: []});
    MockApiClient.addMockResponse({url: '/assistant/', body: []});
  });

  async function renderNavigation(pathname: string, org = organization) {
    render(
      <PrimaryNavigationContextProvider>
        <Navigation />
      </PrimaryNavigationContextProvider>,
      {organization: org, initialRouterConfig: {location: {pathname}}}
    );
    // The active group's section loads lazily; its title marks it as mounted.
    const secondaryNavigation = await screen.findByRole('navigation', {
      name: 'Secondary Navigation',
    });
    await within(secondaryNavigation).findByText(/^(Explore|Seer)$/);
  }

  it('renders the Investigations link with an alpha badge', async () => {
    await renderNavigation('/organizations/org-slug/seer/investigations/');

    const investigations = screen.getByRole('link', {name: /Investigations/});
    expect(investigations).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/investigations/'
    );
    expect(within(investigations).getByLabelText('alpha')).toBeInTheDocument();
  });

  it('marks Investigations as active on investigation detail pages', async () => {
    await renderNavigation(
      '/organizations/org-slug/seer/investigations/investigation-1/'
    );

    expect(screen.getByRole('link', {name: /Investigations/})).toHaveAttribute(
      'aria-current',
      'page'
    );
  });

  it('renders Automations with an alpha badge above Investigations', async () => {
    await renderNavigation(
      '/organizations/org-slug/seer/automations/',
      OrganizationFixture({
        features: ['investigations', 'seer-automations'],
        openMembership: true,
      })
    );

    const automations = screen.getByRole('link', {name: /Automations/});
    const investigations = screen.getByRole('link', {name: /Investigations/});
    expect(automations).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/automations/'
    );
    expect(automations).toHaveAttribute('aria-current', 'page');
    expect(within(automations).getByLabelText('alpha')).toBeInTheDocument();
    expect(
      automations.compareDocumentPosition(investigations) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it('renders only Automations when investigations is unavailable', async () => {
    await renderNavigation(
      '/organizations/org-slug/seer/automations/',
      OrganizationFixture({features: ['seer-automations'], openMembership: false})
    );

    expect(screen.getByRole('link', {name: /Automations/})).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: /Investigations/})).not.toBeInTheDocument();
  });

  it('does not render Automations without the automations flag', async () => {
    await renderNavigation('/organizations/org-slug/seer/investigations/');

    expect(screen.queryByRole('link', {name: /Automations/})).not.toBeInTheDocument();
  });

  it('renders Classifiers with an alpha badge below Investigations', async () => {
    await renderNavigation(
      '/organizations/org-slug/seer/classifiers/',
      OrganizationFixture({
        features: ['investigations', 'classifiers-ui'],
        openMembership: true,
      })
    );

    const investigations = screen.getByRole('link', {name: /Investigations/});
    const classifiers = screen.getByRole('link', {name: /Classifiers/});
    expect(classifiers).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/classifiers/'
    );
    expect(classifiers).toHaveAttribute('aria-current', 'page');
    expect(within(classifiers).getByLabelText('alpha')).toBeInTheDocument();
    expect(
      investigations.compareDocumentPosition(classifiers) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it('renders only Classifiers when investigations and automations are unavailable', async () => {
    await renderNavigation(
      '/organizations/org-slug/seer/classifiers/',
      OrganizationFixture({features: ['classifiers-ui'], openMembership: false})
    );

    expect(screen.getByRole('link', {name: /Classifiers/})).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: /Investigations/})).not.toBeInTheDocument();
    expect(screen.queryByRole('link', {name: /Automations/})).not.toBeInTheDocument();
  });

  it('does not render Classifiers without the classifiers-ui flag', async () => {
    await renderNavigation('/organizations/org-slug/seer/investigations/');

    expect(screen.queryByRole('link', {name: /Classifiers/})).not.toBeInTheDocument();
  });

  it.each([
    ['investigations is disabled', {features: [], openMembership: true}],
    ['membership is closed', {features: ['investigations'], openMembership: false}],
  ])('renders no Seer sidebar content when %s', async (_, orgProps) => {
    await renderNavigation(
      '/organizations/org-slug/seer/investigations/',
      OrganizationFixture(orgProps)
    );

    expect(screen.queryByRole('link', {name: /Investigations/})).not.toBeInTheDocument();
  });
});
