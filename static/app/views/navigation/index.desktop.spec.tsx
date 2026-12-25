import * as Sentry from '@sentry/react';
import {focusManager} from '@tanstack/react-query';
import {DashboardListItemFixture} from 'sentry-fixture/dashboard';
import {GroupSearchViewFixture} from 'sentry-fixture/groupSearchView';
import {InboxItemFixture} from 'sentry-fixture/inboxItem';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  cleanup,
  fireEvent,
  render,
  type RouterConfig,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import * as modal from 'sentry/actionCreators/modal';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationsStore} from 'sentry/stores/organizationsStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {trackAnalytics} from 'sentry/utils/analytics';
import Inbox from 'sentry/views/inbox';
import {Navigation} from 'sentry/views/navigation';

import {
  NAVIGATION_SIDEBAR_COLLAPSE_DELAY_MS,
  NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY,
  getSettingsLastProjectKey,
} from './constants';
import {PrimaryNavigationContextProvider} from './primaryNavigationContext';

const ALL_AVAILABLE_FEATURES = [
  'insight-modules',
  'discover',
  'discover-basic',
  'discover-query',
  'dashboards-prebuilt-insights-dashboards',
  'session-replay-ui',
  'ourlogs-enabled',
  'profiling',
  'visibility-explore-view',
];

jest.mock('sentry/utils/analytics');

const mockUsingCustomerDomain = jest.fn();
const mockCustomerDomain = jest.fn();

// Navigation inference tests are slow and will exceed the default 5 second timeout.
jest.setTimeout(30_000);

jest.mock('sentry/constants', () => {
  const sentryConstant = jest.requireActual('sentry/constants');
  return {
    ...sentryConstant,
    get USING_CUSTOMER_DOMAIN() {
      return mockUsingCustomerDomain();
    },
    get CUSTOMER_DOMAIN() {
      return mockCustomerDomain();
    },
  };
});

function navigationContext({
  organization,
  initialRouterConfig,
}: {
  initialRouterConfig?: RouterConfig;
  organization?: Parameters<typeof OrganizationFixture>[0];
} = {}) {
  return {
    organization: OrganizationFixture({
      features: ALL_AVAILABLE_FEATURES,
      ...organization,
    }),
    initialRouterConfig: {
      location: {pathname: '/organizations/org-slug/issues/'},
      ...initialRouterConfig,
    },
  };
}

function assertActivePrimaryNavLink(link: HTMLElement) {
  expect(link).toHaveAttribute('aria-current', 'location');
  expect(link).not.toHaveAttribute('aria-selected');
}

function assertActiveSecondaryNavLink(link: HTMLElement) {
  expect(link).toHaveAttribute('aria-current', 'page');
  expect(link).not.toHaveAttribute('aria-selected');
}

function assertInactiveNavLink(link: HTMLElement) {
  expect(link).not.toHaveAttribute('aria-current');
  expect(link).not.toHaveAttribute('aria-selected');
}

function assertValidListHTML(list: HTMLElement) {
  expect(list.tagName).toBe('UL');
  expect(list.children.length).toBeGreaterThan(0);
  Array.from(list.children).forEach(child => {
    expect(child.tagName).toBe('LI');

    if (child.querySelector('hr, [role="separator"]')) {
      expect(child.children).toHaveLength(1);
    } else {
      expect(child.querySelectorAll('a, [role="link"]')).toHaveLength(1);
    }
  });
}

function mockUnreadCount(count: number) {
  return MockApiClient.addMockResponse({
    url: '/organizations/org-slug/inbox/count/',
    match: [MockApiClient.matchQuery({is_read: 'false', is_archived: undefined})],
    body: {count},
  });
}

function setupMocks() {
  ProjectsStore.reset();
  PageFiltersStore.reset();
  localStorage.clear();
  sessionStorage.clear();
  MockApiClient.clearMockResponses();
  mockUnreadCount(0);

  ConfigStore.set('user', UserFixture());
  ConfigStore.set('customerDomain', null);

  const project = ProjectFixture({hasAccess: false});

  MockApiClient.addMockResponse({url: '/organizations/org-slug/broadcasts/', body: []});
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/projects/',
    body: [project],
  });
  MockApiClient.addMockResponse({url: '/projects/org-slug/project-slug/', body: project});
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
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/dashboards/starred/',
    body: [
      // This ensures that we test the "All Projects", "My projects", "multiple projects" icons
      DashboardListItemFixture({id: '1', title: 'All projects', projects: []}),
      DashboardListItemFixture({id: '2', title: 'My projects', projects: [-1]}),
      DashboardListItemFixture({
        id: '3',
        title: 'Multiple projects',
        projects: [1, 2, 3],
      }),
      DashboardListItemFixture({id: '4', title: 'Single project', projects: [1]}),
    ],
  });

  mockUsingCustomerDomain.mockReturnValue(false);
}

describe('desktop navigation', () => {
  beforeEach(setupMocks);

  it('shows account settings as the active group without an organization', () => {
    render(
      <PrimaryNavigationContextProvider>
        <Navigation />
      </PrimaryNavigationContextProvider>,
      {organization: null, initialRouterConfig: {location: {pathname: '/'}}}
    );

    expect(screen.getByRole('link', {name: 'Settings'})).toHaveAttribute(
      'data-active-group',
      'true'
    );
    expect(screen.getByRole('link', {name: 'Security'})).toBeInTheDocument();
  });

  it('navigates account settings when there is no organization', async () => {
    const {router} = render(
      <PrimaryNavigationContextProvider>
        <Navigation />
      </PrimaryNavigationContextProvider>,
      {
        organization: null,
        initialRouterConfig: {location: {pathname: '/settings/account/details/'}},
      }
    );

    const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
    expect(within(primaryNav).getByRole('link', {name: 'Settings'})).toHaveAttribute(
      'href',
      '/settings/account/'
    );

    const secondaryNav = screen.getByRole('navigation', {name: 'Secondary Navigation'});
    const links = within(secondaryNav).getAllByRole('link');
    expect(links).toHaveLength(10);
    links.forEach(link => {
      expect(link).toHaveAttribute(
        'href',
        expect.stringMatching(/^\/settings\/account\//)
      );
    });
    assertActiveSecondaryNavLink(
      within(secondaryNav).getByRole('link', {name: 'General'})
    );

    await userEvent.click(within(secondaryNav).getByRole('link', {name: 'Security'}));
    expect(router.location.pathname).toBe('/settings/account/security/');
    assertActiveSecondaryNavLink(
      within(secondaryNav).getByRole('link', {name: 'Security'})
    );

    await userEvent.click(
      within(secondaryNav).getByRole('link', {name: 'Email Addresses'})
    );
    expect(router.location.pathname).toBe('/settings/account/emails/');
    assertActiveSecondaryNavLink(
      within(secondaryNav).getByRole('link', {name: 'Email Addresses'})
    );
  });

  it('collapses a settings section', async () => {
    render(
      <PrimaryNavigationContextProvider>
        <Navigation />
      </PrimaryNavigationContextProvider>,
      navigationContext({
        initialRouterConfig: {
          location: {pathname: '/settings/org-slug/projects/project-slug/'},
          route: '/settings/:orgId/projects/:projectId/',
        },
      })
    );

    const processing = screen.getByRole('button', {name: 'Processing'});
    expect(processing).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', {name: 'Inbound Filters'})).toBeInTheDocument();

    await userEvent.click(processing);
    expect(processing).toHaveAttribute('aria-expanded', 'false');
    await waitFor(() =>
      expect(
        screen.queryByRole('link', {name: 'Inbound Filters'})
      ).not.toBeInTheDocument()
    );
  });

  describe('settings', () => {
    beforeEach(() => {
      ProjectsStore.loadInitialData([
        ProjectFixture(),
        ProjectFixture({id: '999', slug: 'second-project'}),
      ]);
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/second-project/',
        body: ProjectFixture({id: '999', slug: 'second-project'}),
      });
    });

    it('opens the organization menu for the second tour step and closes it on Done', async () => {
      MockApiClient.addMockResponse({
        url: '/assistant/',
        body: [{guide: 'tour.settings_navigation', seen: false}],
      });
      MockApiClient.addMockResponse({url: '/assistant/', method: 'PUT', body: {}});
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );
      expect(await screen.findByText('Access Settings here')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(
        await screen.findByText('Quick settings-access for your important Projects')
      ).toBeInTheDocument();
      expect(screen.getByRole('menuitemradio', {name: 'Settings'})).toBeInTheDocument();
      expect(router.location.pathname).toBe('/organizations/org-slug/issues/');
      await userEvent.click(screen.getByRole('button', {name: 'Previous'}));
      expect(await screen.findByText('Access Settings here')).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Settings'})
      ).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      await userEvent.click(screen.getByRole('button', {name: 'Done'}));
      expect(screen.queryByRole('button', {name: 'Done'})).not.toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Settings'})
      ).not.toBeInTheDocument();
    });

    it('keeps the tour running when going back with the All Projects submenu open', async () => {
      MockApiClient.addMockResponse({
        url: '/assistant/',
        body: [{guide: 'tour.settings_navigation', seen: false}],
      });
      MockApiClient.addMockResponse({url: '/assistant/', method: 'PUT', body: {}});
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );
      await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
      expect(
        await screen.findByText('Quick settings-access for your important Projects')
      ).toBeInTheDocument();
      await userEvent.hover(screen.getByRole('menuitem', {name: 'View All Projects'}));
      expect(await screen.findByPlaceholderText('Search')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Previous'}));
      expect(await screen.findByText('Access Settings here')).toBeInTheDocument();
    });

    it('keeps keyboard focus in the tour while it opens the organization menu', async () => {
      MockApiClient.addMockResponse({
        url: '/assistant/',
        body: [{guide: 'tour.settings_navigation', seen: false}],
      });
      MockApiClient.addMockResponse({url: '/assistant/', method: 'PUT', body: {}});
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );
      expect(await screen.findByText('Access Settings here')).toBeInTheDocument();
      await userEvent.tab({shift: true});
      expect(screen.getByRole('button', {name: 'Next'})).toHaveFocus();
      await userEvent.keyboard('{Enter}');
      const guide = await screen.findByText(
        'Quick settings-access for your important Projects'
      );
      await waitFor(() => expect(guide.closest('[role="dialog"]')).toHaveFocus());
      await userEvent.keyboard('{Escape}');
      expect(
        screen.queryByText('Quick settings-access for your important Projects')
      ).not.toBeInTheDocument();
      // Nothing had focus before the tour, so focus goes back to the page.
      expect(document.body).toHaveFocus();
    });

    it('explains project creation in the tour when no projects are available', async () => {
      MockApiClient.addMockResponse({
        url: '/assistant/',
        body: [{guide: 'tour.settings_navigation', seen: false}],
      });
      MockApiClient.addMockResponse({url: '/assistant/', method: 'PUT', body: {}});
      ProjectsStore.loadInitialData([]);
      MockApiClient.addMockResponse({url: '/organizations/org-slug/projects/', body: []});
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );
      await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
      expect(
        await screen.findByText(
          'Create your first project from this menu. Then star projects to pin their settings shortcuts to this list.'
        )
      ).toBeInTheDocument();
      expect(
        screen.getByRole('menuitemradio', {name: 'Create Project'})
      ).toBeInTheDocument();
      expect(
        screen.queryByText('Quick settings-access for your important Projects')
      ).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Done'}));
      expect(screen.queryByRole('button', {name: 'Done'})).not.toBeInTheDocument();
    });

    it('shows the settings scope rail', async () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      assertActivePrimaryNavLink(screen.getByRole('link', {name: 'Org'}));
      await waitFor(() =>
        expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
          'href',
          '/settings/org-slug/projects/project-slug/'
        )
      );
      expect(screen.getByRole('link', {name: 'Account'})).toHaveAttribute(
        'href',
        '/settings/account/'
      );
      expect(screen.getByRole('button', {name: 'Back to app'})).toBeInTheDocument();
      expect(screen.queryByRole('link', {name: 'Issues'})).not.toBeInTheDocument();
    });

    it('shows organization settings without account pages', () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      expect(screen.getByText('Organization Name')).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Select an organization'})
      ).not.toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'Organization Tokens'})).toBeInTheDocument();
      expect(
        screen.queryByRole('link', {name: 'Personal Tokens'})
      ).not.toBeInTheDocument();
    });

    describe('with multiple organizations', () => {
      const otherOrganization = OrganizationFixture({
        id: '2',
        slug: 'other-org',
        name: 'Other Org',
      });

      beforeEach(() => {
        OrganizationsStore.load([OrganizationFixture(), otherOrganization]);
        ConfigStore.set('features', new Set(['organizations:create']));
      });

      afterEach(() => {
        // Unmount first so resetting the stores does not update a mounted tree.
        cleanup();
        OrganizationsStore.init();
        ConfigStore.set('features', new Set());
        mockUsingCustomerDomain.mockReset();
        mockCustomerDomain.mockReset();
      });

      it('switches organizations and keeps the settings section', async () => {
        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            initialRouterConfig: {
              location: {pathname: '/settings/org-slug/members/123/'},
              route: '/settings/:orgId/*',
            },
          })
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Select an organization'})
        );
        expect(
          screen.getByRole('button', {name: 'Create Organization'})
        ).toBeInTheDocument();
        await userEvent.click(screen.getByRole('option', {name: 'Other Org'}));

        expect(router.location.pathname).toBe('/settings/other-org/members/');
      });

      it('keeps the section on a customer domain when the org slug matches it', async () => {
        // Customer domain URLs have no org slug, so `members` here is the section
        // even though it is also the current organization's slug.
        const membersOrganization = OrganizationFixture({
          features: ALL_AVAILABLE_FEATURES,
          slug: 'members',
          name: 'Members Org',
        });
        OrganizationsStore.load([membersOrganization, otherOrganization]);
        mockUsingCustomerDomain.mockReturnValue(true);
        mockCustomerDomain.mockReturnValue('members');
        for (const path of [
          'broadcasts',
          'projects',
          'group-search-views/starred',
          'issues-count',
          'explore/all-queries',
          'dashboards/starred',
          'inbox/count',
        ]) {
          MockApiClient.addMockResponse({
            url: `/organizations/members/${path}/`,
            body: [],
          });
        }

        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          {
            organization: membersOrganization,
            initialRouterConfig: {
              location: {pathname: '/settings/members/'},
              route: '/settings/*',
            },
          }
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Select an organization'})
        );
        await userEvent.click(screen.getByRole('option', {name: 'Other Org'}));

        expect(router.location.pathname).toBe('/settings/other-org/members/');
      });

      it('hides the create organization button without permission', async () => {
        ConfigStore.set('features', new Set());
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
          })
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Select an organization'})
        );
        expect(screen.getByRole('option', {name: 'Other Org'})).toBeInTheDocument();
        expect(
          screen.queryByRole('button', {name: 'Create Organization'})
        ).not.toBeInTheDocument();
      });
    });

    it('keeps the settings sidebar expanded when the app sidebar is collapsed', () => {
      localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      expect(screen.queryByTestId('collapsed-secondary-sidebar')).not.toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'Organization Tokens'})).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Collapse'})).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Expand'})).not.toBeInTheDocument();
      expect(localStorage.getItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY)).toBe(
        'true'
      );
    });

    it('shows account settings under the account scope', async () => {
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      await userEvent.click(screen.getByRole('link', {name: 'Account'}));

      expect(router.location.pathname).toBe('/settings/account/');
      assertActivePrimaryNavLink(screen.getByRole('link', {name: 'Account'}));
      expect(screen.getByText('Account Settings')).toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'General'})).toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'Personal Tokens'})).toBeInTheDocument();
    });

    it.each([
      {customerDomain: false, pathname: '/settings/org-slug/projects/'},
      {customerDomain: true, pathname: '/settings/projects/'},
    ])(
      'opens and switches project settings at $pathname',
      async ({customerDomain, pathname}) => {
        mockUsingCustomerDomain.mockReturnValue(customerDomain);
        if (customerDomain) {
          ConfigStore.set('customerDomain', {
            subdomain: 'org-slug',
            organizationUrl: 'https://org-slug.sentry.io',
            sentryUrl: 'https://sentry.io',
          });
        }
        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            initialRouterConfig: {
              location: {pathname},
              route: `${pathname}:projectId?/*`,
            },
          })
        );

        await userEvent.click(screen.getByRole('link', {name: 'Project'}));
        await waitFor(() =>
          expect(router.location.pathname).toBe(`${pathname}project-slug/`)
        );
        assertActivePrimaryNavLink(screen.getByRole('link', {name: 'Project'}));
        assertActiveSecondaryNavLink(screen.getByRole('link', {name: 'General'}));

        // Switching projects keeps the current settings page
        await userEvent.click(screen.getByRole('link', {name: 'Project Teams'}));
        await userEvent.click(screen.getByRole('button', {name: 'Select a project'}));
        await userEvent.click(
          await screen.findByRole('option', {name: 'second-project'})
        );
        expect(router.location.pathname).toBe(`${pathname}second-project/teams/`);
        expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
          'href',
          `${pathname}second-project/`
        );
      }
    );

    it('groups the project selector into my projects and other projects', async () => {
      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'project-slug', isMember: true}),
        ProjectFixture({id: '2', slug: 'python', isMember: false}),
        ProjectFixture({id: '3', slug: 'go', isMember: true, isBookmarked: true}),
      ]);
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {
            location: {pathname: '/settings/org-slug/projects/project-slug/'},
            route: '/settings/org-slug/projects/:projectId?/*',
          },
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Select a project'}));

      const optionNames = (name: string) =>
        within(screen.getByRole('group', {name}))
          .getAllByRole('option')
          .map(option => option.textContent);
      expect(optionNames('My Projects')).toEqual(['go', 'project-slug']);
      expect(optionNames('Other Projects')).toEqual(['python']);
    });

    it('returns to the last selected project after visiting org settings', async () => {
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {
            location: {pathname: '/settings/org-slug/projects/project-slug/'},
            routes: ['/settings/:orgId/', '/settings/:orgId/projects/:projectId/'],
          },
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Select a project'}));
      await userEvent.click(await screen.findByRole('option', {name: 'second-project'}));
      expect(router.location.pathname).toBe(
        '/settings/org-slug/projects/second-project/'
      );

      await userEvent.click(screen.getByRole('link', {name: 'Org'}));
      expect(router.location.pathname).toBe('/settings/org-slug/');
      expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
        'href',
        '/settings/org-slug/projects/second-project/'
      );

      await userEvent.click(screen.getByRole('link', {name: 'Project'}));
      expect(router.location.pathname).toBe(
        '/settings/org-slug/projects/second-project/'
      );
    });

    it('links to the remembered project by ID after it was renamed', async () => {
      sessionStorage.setItem(
        getSettingsLastProjectKey('org-slug'),
        JSON.stringify('999')
      );
      ProjectsStore.loadInitialData([
        ProjectFixture(),
        ProjectFixture({id: '999', slug: 'renamed-project'}),
      ]);
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      await waitFor(() =>
        expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
          'href',
          '/settings/org-slug/projects/renamed-project/'
        )
      );
    });

    it('forgets the remembered project after returning to the app', async () => {
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {
            location: {pathname: '/settings/org-slug/projects/second-project/'},
            routes: [
              '/organizations/:orgId/issues/',
              '/settings/:orgId/',
              '/settings/:orgId/projects/:projectId/',
            ],
          },
        })
      );

      await userEvent.click(screen.getByRole('link', {name: 'Org'}));
      expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
        'href',
        '/settings/org-slug/projects/second-project/'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Back to app'}));
      expect(router.location.pathname).toBe('/organizations/org-slug/issues/');
      act(() => router.navigate('/settings/org-slug/'));

      expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
        'href',
        '/settings/org-slug/projects/project-slug/'
      );
    });

    it('links to the project selected in the page filter', () => {
      PageFiltersStore.onInitializeUrlState({
        projects: [999],
        environments: [],
        datetime: {period: '14d', start: null, end: null, utc: null},
      });
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
        'href',
        '/settings/org-slug/projects/second-project/'
      );
    });

    it('falls back to a bookmarked project, then a project the user is a member of', () => {
      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'a-other', isMember: false}),
        ProjectFixture({id: '2', slug: 'b-member', isMember: true}),
        ProjectFixture({
          id: '3',
          slug: 'c-bookmarked',
          isMember: false,
          isBookmarked: true,
        }),
      ]);
      sessionStorage.setItem(
        getSettingsLastProjectKey('org-slug'),
        JSON.stringify('12345')
      );
      const {unmount} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
        'href',
        '/settings/org-slug/projects/c-bookmarked/'
      );
      unmount();

      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'a-other', isMember: false}),
        ProjectFixture({id: '2', slug: 'b-member', isMember: true}),
      ]);
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      expect(screen.getByRole('link', {name: 'Project'})).toHaveAttribute(
        'href',
        '/settings/org-slug/projects/b-member/'
      );
    });

    it('switches from project key details to the new project key list', async () => {
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {
            location: {pathname: '/settings/org-slug/projects/project-slug/keys/123/'},
            route: '/settings/:orgId/projects/:projectId/',
            children: [
              {
                path: 'keys/',
                handle: {
                  settingsProjectSwitch: {
                    switchTo: '/settings/:orgId/projects/:projectId/keys/',
                  },
                },
                children: [
                  {path: ':keyId/', element: <div />},
                  {index: true, element: <div />},
                ],
              },
            ],
          },
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Select a project'}));
      await userEvent.click(await screen.findByRole('option', {name: 'second-project'}));
      expect(router.location.pathname).toBe(
        '/settings/org-slug/projects/second-project/keys/'
      );
    });

    it('returns to the page settings was entered from', async () => {
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );

      await userEvent.click(screen.getByRole('link', {name: 'Explore'}));
      const exploreLocation = router.location.pathname;
      await userEvent.click(
        screen.getByRole('button', {name: 'Toggle organization menu'})
      );
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Settings'}));
      // Visit another settings page, so browser history alone would not return
      await userEvent.click(screen.getByRole('link', {name: 'Account'}));

      await userEvent.click(screen.getByRole('button', {name: 'Back to app'}));
      expect(router.location.pathname).toBe(exploreLocation);
    });

    it('does not return to a page from another organization', async () => {
      sessionStorage.setItem(
        'settings-return-path:other-org',
        '/organizations/other-org/explore/traces/'
      );
      const {router} = render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          initialRouterConfig: {location: {pathname: '/settings/org-slug/'}},
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Back to app'}));
      expect(router.location.pathname).toBe('/organizations/org-slug/issues/');
    });

    it('does not title the admin navigation as org settings', async () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({initialRouterConfig: {location: {pathname: '/manage/'}}})
      );

      expect(
        await screen.findByRole('link', {name: 'Organizations'})
      ).toBeInTheDocument();
      expect(screen.queryByText('Organization Settings')).not.toBeInTheDocument();
    });
  });

  it('reopens collapsed account navigation without an organization', async () => {
    localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

    render(
      <PrimaryNavigationContextProvider>
        <Navigation />
      </PrimaryNavigationContextProvider>,
      {
        organization: null,
        initialRouterConfig: {location: {pathname: '/settings/account/details/'}},
      }
    );

    await userEvent.hover(screen.getByRole('link', {name: 'Settings'}));
    await userEvent.click(screen.getByRole('button', {name: 'Expand'}));

    expect(localStorage.getItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY)).toBe(
      'false'
    );
    expect(screen.getByRole('link', {name: 'Security'})).toBeInTheDocument();
  });

  describe('accessibility', () => {
    it('renders a skip link', () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );
      expect(
        screen.getByRole('link', {name: 'Skip to main content'})
      ).toBeInTheDocument();
    });

    it('primary navigation links have correct accessible names and hrefs', () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({organization: {features: [...ALL_AVAILABLE_FEATURES]}})
      );

      const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
      const links = within(primaryNav).getAllByRole('link');

      expect(links).toHaveLength(5);
      expect(links[0]).toHaveAccessibleName('Issues');
      expect(links[1]).toHaveAccessibleName('Explore');
      expect(links[2]).toHaveAccessibleName('Dashboards');
      expect(links[3]).toHaveAccessibleName('Insights');
      expect(links[4]).toHaveAccessibleName('Monitors');

      expect(links[0]).toHaveAttribute('href', '/organizations/org-slug/issues/');
      expect(links[2]).toHaveAttribute('href', '/organizations/org-slug/dashboards/');
      expect(links[3]).toHaveAttribute('href', '/organizations/org-slug/insights/');
      expect(links[4]).toHaveAttribute('href', '/organizations/org-slug/monitors/');
    });

    it('hides Insights nav item when insights-to-dashboards-ui-rollout is enabled', () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({
          organization: {
            features: [...ALL_AVAILABLE_FEATURES, 'insights-to-dashboards-ui-rollout'],
          },
        })
      );

      const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
      const links = within(primaryNav).getAllByRole('link');
      const linkNames = links.map(
        link => link.getAttribute('aria-label') ?? link.textContent
      );

      expect(linkNames).not.toContain('Insights');
    });

    it('primary navigation marks exactly one link as active for the current route', () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );

      const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
      const links = within(primaryNav).getAllByRole('link');
      const activeLinks = links.filter(
        l => l.getAttribute('aria-current') === 'location'
      );
      const inactiveLinks = links.filter(
        l => l.getAttribute('aria-current') !== 'location'
      );

      expect(activeLinks).toHaveLength(1);
      activeLinks.forEach(assertActivePrimaryNavLink);
      inactiveLinks.forEach(assertInactiveNavLink);
    });

    it('secondary navigation marks exactly one link as active for the current route', async () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );

      const secondaryNav = screen.getByRole('navigation', {name: 'Secondary Navigation'});
      await within(secondaryNav).findByRole('link', {name: /Starred View 1/});

      const links = within(secondaryNav).getAllByRole('link');
      const activeLinks = links.filter(l => l.getAttribute('aria-current') === 'page');
      const inactiveLinks = links.filter(l => l.getAttribute('aria-current') !== 'page');

      expect(activeLinks).toHaveLength(1);
      activeLinks.forEach(assertActiveSecondaryNavLink);
      inactiveLinks.forEach(assertInactiveNavLink);
    });

    it("What's New button sets aria-expanded on open and resets it on close", async () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );

      const whatsNewButton = screen.getByRole('button', {name: "What's New"});
      expect(whatsNewButton).toHaveAttribute('aria-expanded', 'false');

      await userEvent.click(whatsNewButton);
      expect(whatsNewButton).toHaveAttribute('aria-expanded', 'true');

      await userEvent.click(document.body);
      expect(whatsNewButton).toHaveAttribute('aria-expanded', 'false');
    });

    describe('route inference', () => {
      async function assertNavStructureAndActiveLinksForRoute(
        pathname: string,
        activePrimaryLink: string,
        activeSecondaryLink: string,
        route?: string
      ) {
        const {unmount} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: {features: ALL_AVAILABLE_FEATURES},
            initialRouterConfig: {location: {pathname}, route: route ?? ''},
          })
        );

        const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
        assertActivePrimaryNavLink(
          within(primaryNav).getByRole('link', {name: activePrimaryLink})
        );

        within(primaryNav).getAllByRole('list').forEach(assertValidListHTML);
        within(primaryNav)
          .getAllByRole('link')
          .forEach(link => expect(link.closest('li')).toBeInTheDocument());

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });

        assertActiveSecondaryNavLink(
          await within(secondaryNav).findByRole('link', {name: activeSecondaryLink})
        );
        within(secondaryNav).getAllByRole('list').forEach(assertValidListHTML);
        within(secondaryNav)
          .getAllByRole('link')
          .forEach(link => expect(link.closest('li')).toBeInTheDocument());

        screen.queryAllByRole('img').forEach(img => {
          const hasAlt = img.hasAttribute('alt') && img.getAttribute('alt') !== '';
          const hasAriaLabel =
            img.hasAttribute('aria-label') && img.getAttribute('aria-label') !== '';
          const hasAriaLabelledBy = img.hasAttribute('aria-labelledby');
          expect(hasAlt || hasAriaLabel || hasAriaLabelledBy).toBe(true);
        });

        unmount();
      }

      // [pathname, primary nav label, secondary nav label, route?]
      type RouteCase = [string, string, string, string?];

      it('non-customer domain', async () => {
        const ORG = '/organizations/org-slug';

        const cases: RouteCase[] = [
          // Issues
          [`${ORG}/issues/`, 'Issues', 'Feed'],
          [`${ORG}/issues/errors-outages/`, 'Issues', 'Errors & Outages'],
          [`${ORG}/issues/breached-metrics/`, 'Issues', 'Breached Metrics'],
          [`${ORG}/issues/warnings/`, 'Issues', 'Warnings'],
          [`${ORG}/issues/feedback/`, 'Issues', 'Feedback'],
          [`${ORG}/issues/views/`, 'Issues', 'All Views'],
          [`${ORG}/monitors/`, 'Monitors', 'All Monitors'],
          // Explore
          [`${ORG}/explore/traces/`, 'Explore', 'Traces'],
          [`${ORG}/explore/logs/`, 'Explore', 'Logs'],
          [`${ORG}/explore/errors/`, 'Explore', 'Errors'],
          [`${ORG}/explore/profiles/`, 'Explore', 'Profiles'],
          [`${ORG}/explore/replays/`, 'Explore', 'Replays'],
          [`${ORG}/explore/releases/`, 'Explore', 'Releases'],
          [`${ORG}/explore/saved-queries/`, 'Explore', 'Saved Queries'],
          // Dashboards
          [`${ORG}/dashboards/`, 'Dashboards', 'All Dashboards'],
          // Insights
          [`${ORG}/insights/frontend/`, 'Insights', 'Frontend'],
          [`${ORG}/insights/backend/`, 'Insights', 'Backend'],
          [`${ORG}/insights/mobile/`, 'Insights', 'Mobile'],
          [`${ORG}/insights/ai-agents/`, 'Insights', 'Agents'],
          [`${ORG}/insights/mcp/`, 'Insights', 'MCP'],
          [`${ORG}/monitors/crons/?insightsRedirect=true`, 'Monitors', 'Cron'],
          // Monitors
          [`${ORG}/monitors/`, 'Monitors', 'All Monitors'],
          [`${ORG}/monitors/my-monitors/`, 'Monitors', 'My Monitors'],
          [`${ORG}/monitors/errors/`, 'Monitors', 'Error'],
          [`${ORG}/monitors/metrics/`, 'Monitors', 'Metric'],
          [`${ORG}/monitors/crons/`, 'Monitors', 'Cron'],
          [`${ORG}/monitors/alerts/`, 'Monitors', 'Alerts'],
          // Settings
          ['/settings/org-slug/', 'Org', 'General'],
          [
            '/settings/org-slug/projects/project-slug/teams/',
            'Project',
            'Project Teams',
            '/settings/:orgId/projects/:projectId/teams/',
          ],
        ];

        for (const [pathname, primary, secondary, route] of cases) {
          await assertNavStructureAndActiveLinksForRoute(
            pathname,
            primary,
            secondary,
            route
          );
        }
      });

      it('defaults to Issues secondary nav for an unrecognized path and logs a warning', () => {
        jest.spyOn(Sentry.logger, 'warn');

        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            initialRouterConfig: {location: {pathname: '/unknown-route/'}},
          })
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        expect(
          within(secondaryNav).getByRole('link', {name: 'Feed'})
        ).toBeInTheDocument();

        expect(Sentry.logger.warn).toHaveBeenCalledWith(
          'Unknown navigation group, defaulting to issues',
          {path: 'unknown-route'}
        );
      });

      it('shows admin secondary navigation on /manage/ routes', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({initialRouterConfig: {location: {pathname: '/manage/'}}})
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        await waitFor(() => {
          expect(
            within(secondaryNav).getByRole('link', {name: 'Organizations'})
          ).toBeInTheDocument();
        });
        await waitFor(() => {
          expect(
            within(secondaryNav).getByRole('link', {name: 'Projects'})
          ).toBeInTheDocument();
        });
        await waitFor(() => {
          expect(
            within(secondaryNav).getByRole('link', {name: 'Users'})
          ).toBeInTheDocument();
        });
      });

      it('customer domain', async () => {
        const cases: RouteCase[] = [
          // Issues
          ['/issues/', 'Issues', 'Feed'],
          ['/issues/feedback/', 'Issues', 'Feedback'],
          ['/issues/views/', 'Issues', 'All Views'],
          // Explore
          ['/explore/traces/', 'Explore', 'Traces'],
          ['/explore/logs/', 'Explore', 'Logs'],
          ['/explore/replays/', 'Explore', 'Replays'],
          // Dashboards
          ['/dashboards/', 'Dashboards', 'All Dashboards'],
          // Insights
          ['/insights/frontend/', 'Insights', 'Frontend'],
          ['/insights/backend/', 'Insights', 'Backend'],
          // Monitors
          ['/monitors/', 'Monitors', 'All Monitors'],
          ['/monitors/my-monitors/', 'Monitors', 'My Monitors'],
          // Settings
          ['/settings/organization/', 'Org', 'General'],
          [
            '/settings/projects/project-slug/',
            'Project',
            'General',
            '/settings/projects/:projectId/',
          ],
        ];
        for (const [pathname, primary, secondary, route] of cases) {
          mockUsingCustomerDomain.mockReturnValue(true);
          ConfigStore.set('customerDomain', {
            subdomain: 'org-slug',
            organizationUrl: 'https://org-slug.sentry.io',
            sentryUrl: 'https://sentry.io',
          });
          await assertNavStructureAndActiveLinksForRoute(
            pathname,
            primary,
            secondary,
            route
          );
        }
      });
    });
  });

  describe('seer', () => {
    function renderSeerNavigation(
      organization: Parameters<typeof OrganizationFixture>[0],
      pathname = '/organizations/org-slug/issues/'
    ) {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext({organization, initialRouterConfig: {location: {pathname}}})
      );
      return screen.getByRole('navigation', {name: 'Primary Navigation'});
    }

    it('shows Seer between Issues and Explore with seer-primary-nav', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'seer-primary-nav', 'seer-automations'],
      });

      const links = within(primaryNav).getAllByRole('link');
      expect(links[0]).toHaveAccessibleName('Issues');
      expect(links[1]).toHaveAccessibleName('Seer');
      expect(links[2]).toHaveAccessibleName('Explore');
    });

    it('hides Seer without seer-primary-nav, even with investigations and automations', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'investigations', 'seer-automations'],
        openMembership: true,
      });

      expect(
        within(primaryNav).queryByRole('link', {name: 'Seer'})
      ).not.toBeInTheDocument();
    });

    it('hides Seer with seer-primary-nav but neither investigations nor automations', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'seer-primary-nav', 'investigations'],
        openMembership: false,
      });

      expect(
        within(primaryNav).queryByRole('link', {name: 'Seer'})
      ).not.toBeInTheDocument();
    });

    it('links Seer to automations when automations is enabled', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'seer-primary-nav', 'seer-automations'],
      });

      expect(within(primaryNav).getByRole('link', {name: 'Seer'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/seer/automations/'
      );
    });

    it('links Seer to investigations when automations is disabled', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'seer-primary-nav', 'investigations'],
        openMembership: true,
      });

      expect(within(primaryNav).getByRole('link', {name: 'Seer'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/seer/investigations/'
      );
    });

    it('hides Seer with classifiers-ui but without seer-primary-nav', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'classifiers-ui'],
      });

      expect(
        within(primaryNav).queryByRole('link', {name: 'Seer'})
      ).not.toBeInTheDocument();
    });

    it('links Seer to classifiers when only classifiers is enabled', () => {
      const primaryNav = renderSeerNavigation({
        features: [...ALL_AVAILABLE_FEATURES, 'seer-primary-nav', 'classifiers-ui'],
        openMembership: false,
      });

      expect(within(primaryNav).getByRole('link', {name: 'Seer'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/seer/classifiers/'
      );
    });

    it('marks Seer as active on seer routes', () => {
      const primaryNav = renderSeerNavigation(
        {
          features: [...ALL_AVAILABLE_FEATURES, 'seer-primary-nav', 'investigations'],
          openMembership: true,
        },
        '/organizations/org-slug/seer/investigations/investigation-1/'
      );

      assertActivePrimaryNavLink(within(primaryNav).getByRole('link', {name: 'Seer'}));
      assertInactiveNavLink(within(primaryNav).getByRole('link', {name: 'Explore'}));
    });
  });

  describe('command palette', () => {
    it('renders the command palette button first in the footer', async () => {
      const toggleCommandPalette = jest
        .spyOn(modal, 'toggleCommandPalette')
        .mockResolvedValue(undefined);

      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        navigationContext()
      );

      const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
      const button = within(primaryNav).getByRole('button', {name: 'Command Palette'});
      expect(button).toHaveAttribute('aria-keyshortcuts', 'Control+K');

      const buttons = within(primaryNav).getAllByRole('button');
      expect(buttons.indexOf(button)).toBe(
        buttons.indexOf(within(primaryNav).getByRole('button', {name: "What's New"})) - 1
      );

      await userEvent.hover(button);
      expect(await screen.findByText('Ctrl', {selector: 'kbd'})).toBeInTheDocument();

      await userEvent.click(button);
      expect(toggleCommandPalette).toHaveBeenCalledWith(
        {},
        expect.objectContaining({slug: 'org-slug'}),
        expect.anything(),
        expect.any(Function),
        'button',
        undefined
      );
      toggleCommandPalette.mockRestore();
    });

    it('does not render the command palette button without an organization', () => {
      render(
        <PrimaryNavigationContextProvider>
          <Navigation />
        </PrimaryNavigationContextProvider>,
        {
          organization: null,
          initialRouterConfig: {location: {pathname: '/settings/account/details/'}},
        }
      );

      expect(
        screen.queryByRole('button', {name: 'Command Palette'})
      ).not.toBeInTheDocument();
    });
  });

  describe('interactions', () => {
    describe('secondary Navigation', () => {
      it('shows content for the active primary group', () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        expect(
          within(secondaryNav).getByRole('link', {name: 'Feed'})
        ).toBeInTheDocument();
      });

      it('can collapse a section', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        expect(
          await within(secondaryNav).findByRole('link', {name: /Starred View 1/})
        ).toBeInTheDocument();

        await userEvent.click(
          within(secondaryNav).getByRole('button', {name: 'Starred Views'})
        );

        await waitFor(() => {
          expect(
            within(secondaryNav).queryByRole('link', {name: /Starred View 1/})
          ).not.toBeInTheDocument();
        });
      });

      it('can expand a collapsed section', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        await within(secondaryNav).findByRole('link', {name: /Starred View 1/});

        await userEvent.click(
          within(secondaryNav).getByRole('button', {name: 'Starred Views'})
        );
        await waitFor(() => {
          expect(
            within(secondaryNav).queryByRole('link', {name: /Starred View 1/})
          ).not.toBeInTheDocument();
        });

        await userEvent.click(
          within(secondaryNav).getByRole('button', {name: 'Starred Views'})
        );
        expect(
          await within(secondaryNav).findByRole('link', {name: /Starred View 1/})
        ).toBeInTheDocument();
      });
    });

    describe('secondary sidebar', () => {
      it('can collapse the sidebar', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        await userEvent.click(screen.getByRole('button', {name: 'Collapse'}));

        expect(screen.getByTestId('collapsed-secondary-sidebar')).toBeInTheDocument();
      });

      it('can expand a collapsed sidebar', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        await userEvent.click(screen.getByRole('button', {name: 'Collapse'}));
        await userEvent.click(screen.getByRole('button', {name: 'Expand'}));

        expect(
          screen.queryByTestId('collapsed-secondary-sidebar')
        ).not.toBeInTheDocument();
      });

      it('can collapse the sidebar via Ctrl+B keyboard shortcut', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        await userEvent.keyboard('{Control>}b{/Control}');

        expect(screen.getByTestId('collapsed-secondary-sidebar')).toBeInTheDocument();
      });

      it('can expand a collapsed sidebar via Ctrl+B keyboard shortcut', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext()
        );

        await userEvent.keyboard('{Control>}b{/Control}');
        expect(screen.getByTestId('collapsed-secondary-sidebar')).toBeInTheDocument();

        await userEvent.keyboard('{Control>}b{/Control}');
        expect(
          screen.queryByTestId('collapsed-secondary-sidebar')
        ).not.toBeInTheDocument();
      });

      describe('persistence', () => {
        it('defaults to expanded when no localStorage key exists', () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          expect(
            screen.queryByTestId('collapsed-secondary-sidebar')
          ).not.toBeInTheDocument();
          expect(screen.getByRole('button', {name: 'Collapse'})).toBeInTheDocument();
        });

        it('restores collapsed state from localStorage on mount', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          expect(
            await screen.findByTestId('collapsed-secondary-sidebar')
          ).toBeInTheDocument();
          expect(screen.getByRole('button', {name: 'Expand'})).toBeInTheDocument();
        });

        it('persists collapsed state to localStorage when collapsing', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await userEvent.click(screen.getByRole('button', {name: 'Collapse'}));

          expect(
            localStorage.getItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY)
          ).toBe('true');
        });

        describe('hover', () => {
          beforeEach(() => {
            jest.useFakeTimers();
          });

          afterEach(() => {
            try {
              cleanup();
              act(() => jest.runOnlyPendingTimers());
            } finally {
              jest.useRealTimers();
            }
          });

          it('does not update localStorage when peek is triggered by hover', async () => {
            localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

            render(
              <PrimaryNavigationContextProvider>
                <Navigation />
              </PrimaryNavigationContextProvider>,
              navigationContext()
            );

            await screen.findByTestId('collapsed-secondary-sidebar');

            await userEvent.hover(
              screen.getByRole('navigation', {name: 'Primary Navigation'}),
              {delay: null}
            );
            await waitFor(() => {
              expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
                'data-visible',
                'true'
              );
            });

            expect(
              localStorage.getItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY)
            ).toBe('true');
          });
        });

        it('persists expanded state to localStorage when expanding', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await screen.findByTestId('collapsed-secondary-sidebar');

          await userEvent.click(screen.getByRole('button', {name: 'Expand'}));

          expect(
            localStorage.getItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY)
          ).toBe('false');
        });
      });

      describe('peek preview', () => {
        beforeEach(() => {
          jest.useFakeTimers();
        });

        afterEach(() => {
          try {
            cleanup();
            act(() => jest.runOnlyPendingTimers());
          } finally {
            jest.useRealTimers();
          }
        });

        it('shows the sidebar on hover when collapsed', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await screen.findByTestId('collapsed-secondary-sidebar');
          expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
            'data-visible',
            'false'
          );

          await userEvent.hover(
            screen.getByRole('navigation', {name: 'Primary Navigation'}),
            {delay: null}
          );

          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });
        });

        it('hides the sidebar on mouse leave when collapsed', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await screen.findByTestId('collapsed-secondary-sidebar');

          await userEvent.hover(
            screen.getByRole('navigation', {name: 'Primary Navigation'}),
            {delay: null}
          );
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });

          await userEvent.unhover(
            screen.getByRole('navigation', {name: 'Primary Navigation'}),
            {delay: null}
          );
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'false'
            );
          });
        });

        it('hides the sidebar on mouse leave when a collapsible section is expanded', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await screen.findByTestId('collapsed-secondary-sidebar');

          const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
          await userEvent.hover(primaryNav, {delay: null});
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });
          expect(screen.getByRole('button', {name: 'Autofix'})).toHaveAttribute(
            'aria-expanded',
            'true'
          );

          await userEvent.unhover(primaryNav, {delay: null});
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'false'
            );
          });
        });

        it('keeps the sidebar open on mouse leave while a popup is open', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await screen.findByTestId('collapsed-secondary-sidebar');

          const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
          await userEvent.hover(primaryNav, {delay: null});
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });

          const whatsNewButton = screen.getByRole('button', {name: "What's New"});
          await userEvent.click(whatsNewButton, {delay: null});
          expect(whatsNewButton).toHaveAttribute('aria-expanded', 'true');

          await userEvent.unhover(primaryNav, {delay: null});
          // Wait past the collapse delay so a close would have happened.
          act(() => jest.advanceTimersByTime(NAVIGATION_SIDEBAR_COLLAPSE_DELAY_MS + 100));
          expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
            'data-visible',
            'true'
          );
        });

        it('shows the sidebar when a nav element receives keyboard focus while collapsed', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          await screen.findByTestId('collapsed-secondary-sidebar');
          expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
            'data-visible',
            'false'
          );

          // Tab once to focus the skip link, then again to reach a nav element
          const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
          await user.tab();
          await user.tab();

          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });
        });

        it('shows hovered group content when sidebar is expanded', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({
              initialRouterConfig: {
                location: {pathname: '/organizations/org-slug/issues/'},
              },
            })
          );

          const secondaryNav = screen.getByRole('navigation', {
            name: 'Secondary Navigation',
          });
          expect(
            within(secondaryNav).getByRole('link', {name: 'Feed'})
          ).toBeInTheDocument();

          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}), {
            delay: null,
          });

          // Re-query secondary nav because AnimatePresence remounts it with a new key
          expect(await screen.findByRole('link', {name: 'Traces'})).toBeInTheDocument();
        });

        it('shows hovered group content in the peek view when sidebar is collapsed', async () => {
          localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({
              initialRouterConfig: {
                location: {pathname: '/organizations/org-slug/issues/'},
              },
            })
          );

          await screen.findByTestId('collapsed-secondary-sidebar');

          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}), {
            delay: null,
          });

          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });

          const secondaryNav = screen.getByRole('navigation', {
            name: 'Secondary Navigation',
          });
          expect(
            await within(secondaryNav).findByRole('link', {name: 'Traces'})
          ).toBeInTheDocument();
        });
      });
    });

    describe('universal inbox', () => {
      const inboxPath = '/organizations/org-slug/inbox/';
      const universalInbox = {features: [...ALL_AVAILABLE_FEATURES, 'universal-inbox']};

      afterEach(() => {
        focusManager.setFocused(undefined);
      });

      it('does not fetch unread counts when universal inbox is disabled', async () => {
        const countRequest = mockUnreadCount(5);
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: {
              features: [
                ...ALL_AVAILABLE_FEATURES,
                'issue-inbox',
                'universal-inbox-recording',
              ],
            },
          })
        );

        const inboxLink = await screen.findByRole('link', {name: /Inbox/});
        expect(inboxLink).toHaveAttribute(
          'href',
          '/organizations/org-slug/issues/inbox/'
        );
        expect(countRequest).not.toHaveBeenCalled();
      });

      it('counts unread items using saved filters even when a link overrides them', async () => {
        const context = navigationContext({
          organization: universalInbox,
          initialRouterConfig: {
            location: {pathname: inboxPath, query: {recipient: 'user'}},
          },
        });
        localStorage.setItem(
          `universal-inbox-filters:${context.organization.id}:${UserFixture().id}`,
          JSON.stringify(
            '?recipient=team&subjectType=issue&eventType=issue.team_mentioned'
          )
        );
        MockApiClient.addMockResponse({url: inboxPath, body: []});
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/inbox/count/',
          match: [
            MockApiClient.matchQuery({
              is_read: 'false',
              recipient: ['team'],
              subject_type: ['issue'],
              event_type: ['issue.team_mentioned'],
            }),
          ],
          body: {count: 2},
        });
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
            <Inbox />
          </PrimaryNavigationContextProvider>,
          context
        );

        expect(
          await screen.findByRole('link', {name: 'Inbox (2 unread items)'})
        ).toBeInTheDocument();

        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/inbox/count/',
          match: [MockApiClient.matchQuery({is_read: 'false', recipient: undefined})],
          body: {count: 5},
        });
        await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
        await userEvent.click(screen.getByRole('option', {name: 'Me & my teams'}));
        await userEvent.keyboard('{Escape}');
        expect(
          await screen.findByRole('link', {name: 'Inbox (5 unread items)'})
        ).toBeInTheDocument();
      });

      it.each(['subjectType', 'eventType'])(
        'skips the unread count when no %s is selected',
        async key => {
          const context = navigationContext({organization: universalInbox});
          localStorage.setItem(
            `universal-inbox-filters:${context.organization.id}:${UserFixture().id}`,
            JSON.stringify(`?${key}=`)
          );
          const countRequest = mockUnreadCount(5);
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            context
          );

          expect(await screen.findByRole('link', {name: 'Inbox'})).toBeInTheDocument();
          expect(countRequest).not.toHaveBeenCalled();
        }
      );

      it('updates the unread count after reading, archiving, and restoring inbox items', async () => {
        const firstItem = InboxItemFixture();
        const secondItem = InboxItemFixture({
          id: '2',
          subject: {...firstItem.subject, id: '2', title: 'Second issue'},
        });
        MockApiClient.addMockResponse({url: inboxPath, body: [firstItem, secondItem]});
        MockApiClient.addMockResponse({
          url: inboxPath,
          method: 'PUT',
          body: {updatedCount: 1},
        });
        // One unread item is on a later page.
        mockUnreadCount(3);
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
            <Inbox />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: universalInbox,
            initialRouterConfig: {location: {pathname: inboxPath}},
          })
        );
        expect(
          await screen.findByRole('link', {name: 'Inbox (3 unread items)'})
        ).toBeInTheDocument();

        const readItem = {...firstItem, isUnread: false, unreadEventCount: 0};
        MockApiClient.addMockResponse({url: inboxPath, body: [readItem, secondItem]});
        mockUnreadCount(2);
        await userEvent.click(
          await screen.findByRole('checkbox', {name: `Select ${firstItem.subject.title}`})
        );
        await userEvent.click(screen.getByRole('button', {name: 'Mark as read'}));
        expect(
          await screen.findByRole('link', {name: 'Inbox (2 unread items)'})
        ).toBeInTheDocument();

        MockApiClient.addMockResponse({url: inboxPath, body: [readItem]});
        mockUnreadCount(1);
        await userEvent.click(
          screen.getByRole('button', {name: 'Actions for Second issue'})
        );
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Archive'})
        );
        expect(
          await screen.findByRole('link', {name: 'Inbox (1 unread item)'})
        ).toBeInTheDocument();
        const undo = await screen.findByRole('button', {name: 'Undo'});

        MockApiClient.addMockResponse({url: inboxPath, body: [readItem, secondItem]});
        mockUnreadCount(2);
        await userEvent.click(undo);
        expect(
          await screen.findByRole('link', {name: 'Inbox (2 unread items)'})
        ).toBeInTheDocument();
      });

      it('refetches unread count when the window regains focus', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/inbox/count/',
          match: [MockApiClient.matchQuery({is_read: 'false', recipient: ['user']})],
          body: {count: 2},
        });
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: universalInbox})
        );
        expect(
          await screen.findByRole('link', {name: 'Inbox (2 unread items)'})
        ).toBeInTheDocument();

        mockUnreadCount(0);
        act(() => focusManager.setFocused(false));
        act(() => focusManager.setFocused(true));
        expect(await screen.findByRole('link', {name: 'Inbox'})).toBeInTheDocument();
      });

      it('does not render a secondary navigation on the inbox', () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: universalInbox,
            initialRouterConfig: {location: {pathname: '/organizations/org-slug/inbox/'}},
          })
        );

        assertActivePrimaryNavLink(screen.getByRole('link', {name: 'Inbox'}));
        expect(
          screen.queryByRole('navigation', {name: 'Secondary Navigation'})
        ).not.toBeInTheDocument();
        expect(
          screen.queryByTestId('collapsed-secondary-sidebar')
        ).not.toBeInTheDocument();
      });

      it('does not render a collapsed secondary navigation on the inbox', async () => {
        localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');

        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: universalInbox,
            initialRouterConfig: {location: {pathname: '/organizations/org-slug/inbox/'}},
          })
        );

        await userEvent.hover(
          screen.getByRole('navigation', {name: 'Primary Navigation'})
        );
        expect(
          screen.queryByTestId('collapsed-secondary-sidebar')
        ).not.toBeInTheDocument();
      });

      it('previews groups on hover', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: universalInbox})
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        expect(
          within(secondaryNav).getByRole('link', {name: 'Feed'})
        ).toBeInTheDocument();

        await userEvent.hover(screen.getByRole('link', {name: 'Explore'}));

        expect(await screen.findByRole('link', {name: 'Traces'})).toBeInTheDocument();
      });

      describe('hover', () => {
        beforeEach(() => {
          jest.useFakeTimers();
        });

        afterEach(() => {
          try {
            cleanup();
            act(() => jest.runOnlyPendingTimers());
          } finally {
            jest.useRealTimers();
          }
        });

        async function hoverAndWait(name: string) {
          await userEvent.hover(screen.getByRole('link', {name}), {delay: null});
          // Advance past the longest hover activation delay.
          act(() => jest.advanceTimersByTime(250));
        }

        it('does not preview anything when hovering Inbox', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: universalInbox})
          );

          await hoverAndWait('Inbox');

          const secondaryNav = screen.getByRole('navigation', {
            name: 'Secondary Navigation',
          });
          expect(
            within(secondaryNav).getByRole('link', {name: 'Feed'})
          ).toBeInTheDocument();
        });

        it('previews hovered groups as an overlay right after opening the inbox', async () => {
          const {router} = render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: universalInbox})
          );

          // The pointer enters the nav while it is still expanded, opens the inbox
          // from the rail, and moves on to another item without leaving the nav.
          // fireEvent keeps the parent from receiving a second mouseenter, which
          // is what happens in a browser.
          const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
          fireEvent.mouseEnter(primaryNav.parentElement!);
          fireEvent.click(screen.getByRole('link', {name: 'Inbox'}));
          expect(router.location.pathname).toBe('/organizations/org-slug/inbox/');
          fireEvent.mouseOver(screen.getByRole('link', {name: 'Explore'}));

          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });
          expect(await screen.findByRole('link', {name: 'Traces'})).toBeInTheDocument();
        });

        it('hides the inbox overlay when hovering an item without a secondary navigation', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({
              organization: universalInbox,
              initialRouterConfig: {
                location: {pathname: '/organizations/org-slug/inbox/'},
              },
            })
          );

          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}), {
            delay: null,
          });
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });

          await userEvent.hover(screen.getByRole('link', {name: 'Inbox'}), {delay: null});
          await waitFor(() => {
            expect(
              screen.queryByTestId('collapsed-secondary-sidebar')
            ).not.toBeInTheDocument();
          });

          // Moving on to an item with a secondary navigation shows it again.
          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}), {
            delay: null,
          });
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });
        });

        it('previews hovered groups as an overlay on the inbox', async () => {
          const {router} = render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({
              organization: universalInbox,
              initialRouterConfig: {
                location: {pathname: '/organizations/org-slug/inbox/'},
              },
            })
          );

          const primaryNav = screen.getByRole('navigation', {name: 'Primary Navigation'});
          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}), {
            delay: null,
          });
          await waitFor(() => {
            expect(screen.getByTestId('collapsed-secondary-sidebar')).toHaveAttribute(
              'data-visible',
              'true'
            );
          });
          expect(await screen.findByRole('link', {name: 'Traces'})).toBeInTheDocument();
          // The inbox decides that the sidebar is collapsed, so it cannot be expanded.
          expect(screen.queryByRole('button', {name: 'Expand'})).not.toBeInTheDocument();

          await userEvent.unhover(primaryNav, {delay: null});
          await waitFor(() => {
            expect(
              screen.queryByTestId('collapsed-secondary-sidebar')
            ).not.toBeInTheDocument();
          });

          // The user's expanded preference is kept for the rest of the app.
          await userEvent.click(screen.getByRole('link', {name: 'Issues'}), {
            delay: null,
          });
          expect(router.location.pathname).toBe('/organizations/org-slug/issues/');
          expect(
            screen.getByRole('navigation', {name: 'Secondary Navigation'})
          ).toBeInTheDocument();
          expect(
            screen.queryByTestId('collapsed-secondary-sidebar')
          ).not.toBeInTheDocument();
          expect(
            localStorage.getItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY)
          ).toBeNull();
        });
      });

      it('shows the secondary navigation after navigating away from the inbox', async () => {
        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: universalInbox,
            initialRouterConfig: {location: {pathname: '/organizations/org-slug/inbox/'}},
          })
        );

        await userEvent.click(screen.getByRole('link', {name: 'Issues'}));
        expect(router.location.pathname).toBe('/organizations/org-slug/issues/');

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        expect(
          within(secondaryNav).getByRole('link', {name: 'Feed'})
        ).toBeInTheDocument();
      });
    });

    describe('nav peek', () => {
      const navPeek = {features: [...ALL_AVAILABLE_FEATURES, 'nav-peek']};
      const navPeekWithInbox = {
        features: [...ALL_AVAILABLE_FEATURES, 'nav-peek', 'universal-inbox'],
      };

      describe('hover', () => {
        beforeEach(() => {
          jest.useFakeTimers();
        });

        afterEach(() => {
          try {
            cleanup();
            act(() => jest.runOnlyPendingTimers());
          } finally {
            jest.useRealTimers();
          }
        });

        it('does not swap the secondary navigation on hover', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          const secondaryNav = screen.getByRole('navigation', {
            name: 'Secondary Navigation',
          });
          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}), {
            delay: null,
          });
          // Advance past the longest hover activation delay.
          act(() => jest.advanceTimersByTime(250));

          expect(
            within(secondaryNav).getByRole('link', {name: 'Feed'})
          ).toBeInTheDocument();
          expect(
            within(secondaryNav).queryByRole('link', {name: 'Traces'})
          ).not.toBeInTheDocument();
        });
      });

      it('previews the current item while the sidebar is collapsed', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        await userEvent.click(screen.getByRole('button', {name: 'Collapse'}));
        await userEvent.hover(screen.getByRole('link', {name: 'Issues'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        expect(preview.getByRole('link', {name: 'Feed'})).toBeInTheDocument();
        expect(
          screen.queryByRole('navigation', {name: 'Secondary Navigation'})
        ).not.toBeInTheDocument();
        expect(
          screen.queryByTestId('collapsed-secondary-sidebar')
        ).not.toBeInTheDocument();

        expect(screen.queryByRole('button', {name: 'Expand'})).not.toBeInTheDocument();
        await userEvent.hover(
          screen.getByRole('button', {name: 'Toggle organization menu'})
        );
        await userEvent.click(screen.getByRole('button', {name: 'Expand'}));

        const sidebar = within(
          screen.getByRole('navigation', {name: 'Secondary Navigation'})
        );
        expect(sidebar.getByRole('link', {name: 'Feed'})).toBeInTheDocument();
        expect(
          screen.queryByRole('dialog', {name: 'Navigation preview'})
        ).not.toBeInTheDocument();
      });

      it('reveals Expand when the organization switcher receives keyboard focus', async () => {
        localStorage.setItem(NAVIGATION_SIDEBAR_COLLAPSED_LOCAL_STORAGE_KEY, 'true');
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        const switcher = screen.getByRole('button', {name: 'Toggle organization menu'});
        act(() => switcher.focus());
        await userEvent.tab();

        const expand = screen.getByRole('button', {name: 'Expand'});
        expect(expand).toHaveFocus();
        await userEvent.keyboard('{Enter}');
        const sidebar = screen.getByRole('navigation', {name: 'Secondary Navigation'});
        expect(sidebar).toContainElement(document.activeElement as HTMLElement);
      });

      it('shows saved and starred queries together in the Explore preview', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/explore/all-queries/',
          body: [
            {
              id: 1,
              queryType: 'explore',
              name: 'Starred Explore Query',
              dataset: 'spans',
              projects: [],
              starred: true,
              position: 1,
              query: [{query: '', fields: [], groupby: [], visualize: []}],
            },
          ],
        });
        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        const secondaryNav = screen.getByRole('navigation', {
          name: 'Secondary Navigation',
        });
        const primaryNav = within(
          screen.getByRole('navigation', {name: 'Primary Navigation'})
        );
        await userEvent.hover(primaryNav.getByRole('link', {name: 'Explore'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        expect(preview.getByRole('tab', {name: 'Explore'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
        expect(preview.getByRole('link', {name: 'Traces'})).toBeInTheDocument();
        expect(
          within(secondaryNav).getByRole('link', {name: 'Feed'})
        ).toBeInTheDocument();

        await userEvent.hover(preview.getByRole('tab', {name: 'Saved Queries'}));
        await userEvent.click(preview.getByRole('tab', {name: 'Saved Queries'}));
        const queries = within(preview.getByRole('tabpanel', {name: 'Saved Queries'}));
        expect(
          await queries.findByRole('link', {name: 'Starred Explore Query'})
        ).toBeInTheDocument();
        expect(queries.getByRole('separator')).toBeInTheDocument();
        expect(
          preview.queryByRole('tab', {name: 'Starred Queries'})
        ).not.toBeInTheDocument();
        expect(router.location.pathname).toBe('/organizations/org-slug/issues/');

        await userEvent.click(preview.getByRole('link', {name: 'Saved Queries'}));
        expect(router.location.pathname).toBe(
          '/organizations/org-slug/explore/saved-queries/'
        );
        expect(
          screen.queryByRole('dialog', {name: 'Navigation preview'})
        ).not.toBeInTheDocument();
      });

      it('shows Feed with Issue Types and Views with Starred Views in the Issues preview', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({
            organization: navPeek,
            initialRouterConfig: {location: {pathname: '/organizations/org-slug/inbox/'}},
          })
        );

        await userEvent.hover(screen.getByRole('link', {name: 'Issues'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        const feed = within(preview.getByRole('tabpanel', {name: 'Feed'}));
        expect(feed.getByRole('link', {name: 'Feed'})).toBeInTheDocument();
        expect(feed.getByRole('link', {name: 'Feedback'})).toBeInTheDocument();
        expect(feed.getByRole('separator')).toBeInTheDocument();
        expect(preview.queryByRole('tab', {name: 'Issue Types'})).not.toBeInTheDocument();
        expect(preview.getByRole('tab', {name: 'Autofix'})).toBeInTheDocument();

        await userEvent.click(preview.getByRole('tab', {name: 'Views'}));
        const views = within(preview.getByRole('tabpanel', {name: 'Views'}));
        expect(views.getByRole('link', {name: 'All Views'})).toBeInTheDocument();
        expect(
          await views.findByRole('link', {name: /Starred View 1/})
        ).toBeInTheDocument();
        expect(views.getByRole('separator')).toBeInTheDocument();
        expect(
          preview.queryByRole('tab', {name: 'Starred Views'})
        ).not.toBeInTheDocument();
      });

      it('shows monitor types under Monitors with a divider', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        await userEvent.hover(screen.getByRole('link', {name: 'Monitors'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        const monitors = within(preview.getByRole('tabpanel', {name: 'Monitors'}));
        expect(monitors.getByRole('link', {name: 'All Monitors'})).toBeInTheDocument();
        expect(monitors.getByRole('link', {name: 'Cron'})).toBeInTheDocument();
        expect(monitors.getByRole('separator')).toBeInTheDocument();
        expect(
          preview.queryByRole('tab', {name: 'By Monitor Type'})
        ).not.toBeInTheDocument();
        expect(preview.getByRole('tab', {name: 'Alerts'})).toBeInTheDocument();
      });

      it('shows the AI section as its own tab in the Insights preview', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        await userEvent.hover(screen.getByRole('link', {name: 'Insights'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        await userEvent.click(preview.getByRole('tab', {name: 'AI'}));
        const ai = within(preview.getByRole('tabpanel', {name: 'AI'}));
        expect(ai.getByRole('link', {name: 'Agents'})).toBeInTheDocument();
      });

      it('keeps the preview open while hovering across primary items', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        const explore = screen.getByRole('link', {name: 'Explore'});
        const dashboards = screen.getByRole('link', {name: 'Dashboards'});
        await userEvent.hover(explore);

        const dialog = await screen.findByRole('dialog', {name: 'Navigation preview'});
        const preview = within(dialog);
        const traces = preview.getByRole('link', {name: 'Traces'});

        await userEvent.hover(dashboards);
        expect(screen.getByRole('dialog', {name: 'Navigation preview'})).toBe(dialog);
        const allDashboards = preview.getByRole('link', {name: 'All Dashboards'});
        expect(traces).not.toBeInTheDocument();

        await userEvent.hover(explore);
        expect(screen.getByRole('dialog', {name: 'Navigation preview'})).toBe(dialog);
        expect(preview.getByRole('link', {name: 'Traces'})).toBeInTheDocument();
        expect(allDashboards).not.toBeInTheDocument();
      });

      it('dismisses the preview when the pointer moves to the current primary item', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        await userEvent.hover(screen.getByRole('link', {name: 'Explore'}));
        await screen.findByRole('dialog', {name: 'Navigation preview'});

        await userEvent.hover(screen.getByRole('link', {name: 'Issues'}));
        expect(
          screen.queryByRole('dialog', {name: 'Navigation preview'})
        ).not.toBeInTheDocument();
      });

      it('shows a single-section preview without a tab list', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/dashboards/starred/',
          body: [],
        });

        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        await userEvent.hover(screen.getByRole('link', {name: 'Dashboards'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        expect(preview.getByRole('link', {name: 'All Dashboards'})).toBeInTheDocument();
        expect(preview.queryByRole('tablist')).not.toBeInTheDocument();
      });

      it('opens the preview from the keyboard and returns focus on Escape', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        const explore = screen.getByRole('link', {name: 'Explore'});
        act(() => explore.focus());
        await userEvent.keyboard('{ArrowRight}');

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        expect(preview.getByRole('tab', {name: 'Explore'})).toHaveFocus();
        await userEvent.keyboard('{Escape}');
        expect(
          screen.queryByRole('dialog', {name: 'Navigation preview'})
        ).not.toBeInTheDocument();
        await waitFor(() => expect(explore).toHaveFocus());
      });

      it('dismisses a preview on Inbox hover and opens Inbox on click', async () => {
        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeekWithInbox})
        );

        const primaryNav = within(
          screen.getByRole('navigation', {name: 'Primary Navigation'})
        );
        await userEvent.hover(primaryNav.getByRole('link', {name: 'Explore'}));
        await screen.findByRole('dialog', {name: 'Navigation preview'});

        const inbox = primaryNav.getByRole('link', {name: 'Inbox'});
        await userEvent.hover(inbox);
        expect(
          screen.queryByRole('dialog', {name: 'Navigation preview'})
        ).not.toBeInTheDocument();
        expect(router.location.pathname).toBe('/organizations/org-slug/issues/');

        await userEvent.click(inbox);
        expect(router.location.pathname).toBe('/organizations/org-slug/inbox/');
      });

      it('adds a tab for a section that renders after the preview opens', async () => {
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        await userEvent.hover(screen.getByRole('link', {name: 'Dashboards'}));

        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );
        // Starred dashboards render once they load, after "All Dashboards".
        expect(
          await preview.findByRole('tab', {name: 'Starred Dashboards'})
        ).toBeInTheDocument();
        expect(preview.getAllByRole('tab').map(tab => tab.textContent)).toEqual([
          'Dashboards',
          'Starred Dashboards',
        ]);
        expect(
          within(preview.getByRole('tabpanel', {name: 'Dashboards'})).getByRole('link', {
            name: 'All Dashboards',
          })
        ).toBeInTheDocument();
        expect(preview.queryByRole('separator')).not.toBeInTheDocument();
      });

      it('adds a late tab without moving focus from the keyboard-opened preview', async () => {
        let loadDashboards!: () => void;
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/dashboards/starred/',
          body: [DashboardListItemFixture({id: '1', title: 'Starred dashboard'})],
          asyncDelay: new Promise<void>(resolve => (loadDashboards = resolve)),
        });
        render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        const dashboards = screen.getByRole('link', {name: 'Dashboards'});
        act(() => dashboards.focus());
        await userEvent.keyboard('{ArrowRight}');

        const dialog = await screen.findByRole('dialog', {name: 'Navigation preview'});
        const allDashboards = within(dialog).getByRole('link', {name: 'All Dashboards'});
        expect(allDashboards).toHaveFocus();
        act(() => loadDashboards());
        const starredTab = await within(dialog).findByRole('tab', {
          name: 'Starred Dashboards',
        });
        expect(allDashboards).toHaveFocus();

        await userEvent.click(starredTab);
        expect(
          await within(dialog).findByRole('link', {name: 'Starred dashboard'})
        ).toBeInTheDocument();
      });

      it('keeps the preview open when a link opens in a new tab', async () => {
        const {router} = render(
          <PrimaryNavigationContextProvider>
            <Navigation />
          </PrimaryNavigationContextProvider>,
          navigationContext({organization: navPeek})
        );

        const primaryNav = within(
          screen.getByRole('navigation', {name: 'Primary Navigation'})
        );
        await userEvent.hover(primaryNav.getByRole('link', {name: 'Explore'}));
        const preview = within(
          await screen.findByRole('dialog', {name: 'Navigation preview'})
        );

        // jsdom cannot open a new tab, so skip the browser's default action.
        const preventNavigation = (event: MouseEvent) => event.preventDefault();
        document.addEventListener('click', preventNavigation);
        const user = userEvent.setup();
        await user.keyboard('{Meta>}');
        await user.click(preview.getByRole('link', {name: 'Traces'}));
        await user.keyboard('{/Meta}');
        document.removeEventListener('click', preventNavigation);

        expect(router.location.pathname).toBe('/organizations/org-slug/issues/');
        expect(
          screen.getByRole('dialog', {name: 'Navigation preview'})
        ).toBeInTheDocument();
      });

      describe('analytics', () => {
        beforeEach(() => {
          jest.mocked(trackAnalytics).mockClear();
        });

        it('tracks a peek that ends in a secondary item click', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}));
          const preview = within(
            await screen.findByRole('dialog', {name: 'Navigation preview'})
          );
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.peek_opened',
            expect.objectContaining({item: 'explore', trigger: 'hover'})
          );

          await userEvent.click(preview.getByRole('link', {name: 'Traces'}));
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.secondary_item_clicked',
            expect.objectContaining({
              nav_peek_enabled: true,
              tray_state: 'peek',
              ms_since_peek_open: expect.any(Number),
            })
          );
          expect(trackAnalytics).not.toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.anything()
          );
        });

        it('does not track a dismissal after a modifier click in the peek', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}));
          const preview = within(
            await screen.findByRole('dialog', {name: 'Navigation preview'})
          );
          // jsdom cannot open the link in a new tab.
          const preventNewTab = (event: MouseEvent) => event.preventDefault();
          document.addEventListener('click', preventNewTab);
          const user = userEvent.setup();
          await user.keyboard('{Meta>}');
          await user.click(preview.getByRole('link', {name: 'Traces'}));
          await user.keyboard('{/Meta}');
          document.removeEventListener('click', preventNewTab);
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.secondary_item_clicked',
            expect.objectContaining({tray_state: 'peek'})
          );
          expect(
            screen.getByRole('dialog', {name: 'Navigation preview'})
          ).toBeInTheDocument();

          await user.keyboard('{Escape}');
          expect(
            screen.queryByRole('dialog', {name: 'Navigation preview'})
          ).not.toBeInTheDocument();
          expect(trackAnalytics).not.toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.anything()
          );
        });

        it('tracks a modifier click on a reorderable link in the peek', async () => {
          MockApiClient.addMockResponse({
            url: '/organizations/org-slug/dashboards/starred/',
            body: [
              DashboardListItemFixture({id: '1', title: 'All projects', projects: []}),
            ],
          });
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({
              organization: {features: [...navPeek.features, 'dashboards-starred']},
            })
          );

          await userEvent.hover(screen.getByRole('link', {name: 'Dashboards'}));
          const preview = within(
            await screen.findByRole('dialog', {name: 'Navigation preview'})
          );
          await userEvent.click(
            await preview.findByRole('tab', {name: 'Starred Dashboards'})
          );
          // jsdom cannot open the link in a new tab.
          const preventNewTab = (event: MouseEvent) => event.preventDefault();
          document.addEventListener('click', preventNewTab);
          const user = userEvent.setup();
          await user.keyboard('{Meta>}');
          await user.click(preview.getByRole('link', {name: 'All projects'}));
          await user.keyboard('{/Meta}');
          document.removeEventListener('click', preventNewTab);

          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.secondary_item_clicked',
            expect.objectContaining({item: 'dashboard_starred_item', tray_state: 'peek'})
          );
        });

        it('keeps one peek when switching between hover and keyboard on an item', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          const explore = screen.getByRole('link', {name: 'Explore'});
          await userEvent.hover(explore);
          await screen.findByRole('dialog', {name: 'Navigation preview'});
          act(() => explore.focus());
          await userEvent.keyboard('{ArrowRight}');

          expect(
            jest
              .mocked(trackAnalytics)
              .mock.calls.filter(([event]) => event === 'navigation.peek_opened')
          ).toHaveLength(1);
          expect(trackAnalytics).not.toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.anything()
          );
        });

        it('tracks peeks dismissed by switching items and clicking the primary item', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          await userEvent.hover(screen.getByRole('link', {name: 'Explore'}));
          await screen.findByRole('dialog', {name: 'Navigation preview'});
          const dashboards = screen.getByRole('link', {name: 'Dashboards'});
          await userEvent.hover(dashboards);
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.objectContaining({
              item: 'explore',
              reason: 'switched_item',
              trigger: 'hover',
              open_ms: expect.any(Number),
            })
          );

          await userEvent.click(dashboards.querySelector('[data-icon-container]')!);
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.objectContaining({item: 'dashboards', reason: 'primary_clicked'})
          );
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.primary_item_clicked',
            expect.objectContaining({nav_peek_enabled: true, tray_state: 'pinned'})
          );
        });

        it('routes a press on a primary item outside its icon client-side', async () => {
          const {router} = render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          const explore = screen.getByRole('link', {name: 'Explore'});
          await userEvent.hover(explore);
          await screen.findByRole('dialog', {name: 'Navigation preview'});

          await userEvent.click(explore);

          expect(router.location.pathname).toBe(explore.getAttribute('href'));
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.objectContaining({item: 'explore', reason: 'primary_clicked'})
          );
        });

        it('tracks a keyboard peek dismissed with Escape', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext({organization: navPeek})
          );

          act(() => screen.getByRole('link', {name: 'Explore'}).focus());
          await userEvent.keyboard('{ArrowRight}');
          await screen.findByRole('dialog', {name: 'Navigation preview'});
          await userEvent.keyboard('{Escape}');

          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.peek_opened',
            expect.objectContaining({item: 'explore', trigger: 'keyboard'})
          );
          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.peek_dismissed',
            expect.objectContaining({
              item: 'explore',
              reason: 'interact_outside',
              trigger: 'keyboard',
            })
          );
        });

        it('reports a pinned tray without nav-peek', async () => {
          render(
            <PrimaryNavigationContextProvider>
              <Navigation />
            </PrimaryNavigationContextProvider>,
            navigationContext()
          );

          const secondaryNav = within(
            screen.getByRole('navigation', {name: 'Secondary Navigation'})
          );
          await userEvent.click(secondaryNav.getByRole('link', {name: 'Feed'}));

          expect(trackAnalytics).toHaveBeenCalledWith(
            'navigation.secondary_item_clicked',
            expect.objectContaining({nav_peek_enabled: false, tray_state: 'pinned'})
          );
          expect(trackAnalytics).not.toHaveBeenCalledWith(
            'navigation.secondary_item_clicked',
            expect.objectContaining({ms_since_peek_open: expect.anything()})
          );
        });
      });
    });
  });
});
