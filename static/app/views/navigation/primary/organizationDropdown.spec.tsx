import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {CUSTOM_REFERRER_KEY} from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationsStore} from 'sentry/stores/organizationsStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {readStorageValue} from 'sentry/utils/useSessionStorage';

import {OrganizationDropdown} from './organizationDropdown';

describe('OrganizationDropdown', () => {
  const organization = OrganizationFixture({
    access: ['org:read', 'member:read', 'team:read'],
  });

  beforeEach(() => {
    ProjectsStore.reset();
    OrganizationsStore.init();
    ConfigStore.set('user', UserFixture());
    ConfigStore.set('features', new Set());
  });

  it('displays org info and links', async () => {
    render(<OrganizationDropdown />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));

    expect(screen.getByText('Organization Name')).toBeInTheDocument();
    expect(screen.getByText('0 Projects')).toBeInTheDocument();

    expect(
      screen.getByRole('menuitemradio', {name: 'Organization Settings'})
    ).toHaveAttribute('href', `/settings/${organization.slug}/`);
    expect(screen.getByRole('menuitemradio', {name: 'Members'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/members/`
    );
    expect(screen.getByRole('menuitemradio', {name: 'Teams'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/teams/`
    );
  });

  it('shows the shared header in the settings v3 menu', async () => {
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));

    expect(screen.getByText('Organization')).toBeInTheDocument();
    expect(screen.getAllByText('Organization Name')).toHaveLength(1);
    expect(screen.getByText('0 Projects')).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', {name: 'Settings'})).toBeInTheDocument();
  });

  it('does not link to project creation when creation is disabled', async () => {
    const {router} = render(<OrganizationDropdown />, {
      organization: OrganizationFixture({
        ...organization,
        allowMemberProjectCreation: false,
        features: ['settings-v3'],
      }),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    const createProject = screen.getByRole('menuitemradio', {name: 'Create Project'});

    expect(createProject).toHaveAttribute('aria-disabled', 'true');
    expect(createProject).not.toHaveAttribute('href');
    await userEvent.click(createProject);
    expect(router.location.pathname).not.toContain('/projects/new/');
  });

  it('links to project creation when creation is allowed', async () => {
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({
        ...organization,
        access: [...organization.access, 'project:admin'],
        features: ['settings-v3'],
      }),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    expect(screen.getByRole('menuitemradio', {name: 'Create Project'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/insights/projects/new/`
    );
  });

  it('filters projects in the settings v3 All Projects submenu', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'javascript', isMember: true, isBookmarked: true}),
      ProjectFixture({id: '2', slug: 'python', isMember: true}),
    ]);
    const {router} = render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    expect(screen.getByRole('menuitemradio', {name: 'Settings'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/`
    );
    await userEvent.hover(screen.getByRole('menuitem', {name: 'View All Projects'}));

    const search = await screen.findByRole('searchbox', {name: 'Search'});
    await waitFor(() => expect(search).toHaveFocus());
    await userEvent.type(search, 'python');
    const submenu = within(screen.getByRole('menu', {name: 'View All Projects'}));
    expect(
      submenu.queryByRole('menuitemradio', {name: 'javascript'})
    ).not.toBeInTheDocument();
    expect(submenu.getByRole('menuitemradio', {name: 'python'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/projects/python/`
    );
    await userEvent.click(submenu.getByRole('menuitemradio', {name: 'python'}));
    expect(router.location.pathname).toBe(
      `/settings/${organization.slug}/projects/python/`
    );
  });

  it('shows the first five projects alphabetically when none are starred', async () => {
    ProjectsStore.loadInitialData(
      ['project-z', 'project-f', 'project-b', 'project-e', 'project-a', 'project-c'].map(
        (slug, index) => ProjectFixture({id: String(index), slug, isMember: true})
      )
    );
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));

    expect(
      screen
        .getAllByRole('menuitemradio', {name: /^project-/})
        .map(item => item.textContent)
    ).toEqual(['project-a', 'project-b', 'project-c', 'project-e', 'project-f']);
    expect(
      screen.queryByRole('menuitemradio', {name: 'project-z'})
    ).not.toBeInTheDocument();
  });

  it('lists starred projects first, then member projects, then the rest', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'project-a', isMember: true}),
      ProjectFixture({id: '2', slug: 'project-b', isMember: false}),
      ProjectFixture({id: '3', slug: 'project-c', isMember: true}),
      ProjectFixture({id: '4', slug: 'project-y', isMember: true, isBookmarked: true}),
      ProjectFixture({id: '5', slug: 'project-x', isMember: false, isBookmarked: true}),
      ProjectFixture({id: '6', slug: 'project-d', isMember: true}),
    ]);
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));

    expect(
      screen
        .getAllByRole('menuitemradio', {name: /^project-/})
        .map(item => item.textContent)
    ).toEqual(['project-y', 'project-x', 'project-a', 'project-c', 'project-d']);
  });

  it('shows the first five starred projects when more are starred', async () => {
    ProjectsStore.loadInitialData(
      ['project-z', 'project-f', 'project-b', 'project-e', 'project-a', 'project-c'].map(
        (slug, index) =>
          ProjectFixture({id: String(index), slug, isMember: true, isBookmarked: true})
      )
    );
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));

    expect(
      screen
        .getAllByRole('menuitemradio', {name: /^project-/})
        .map(item => item.textContent)
    ).toEqual(['project-a', 'project-b', 'project-c', 'project-e', 'project-f']);
  });

  it('keeps the project order while starring from the open menu', async () => {
    const projects = [
      ProjectFixture({id: '1', slug: 'project-a', isMember: true}),
      ProjectFixture({id: '2', slug: 'project-b', isMember: true}),
    ];
    ProjectsStore.loadInitialData(projects);
    const projectMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project-b/`,
      method: 'PUT',
      body: {...projects[1], isBookmarked: true},
    });
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    const toggle = screen.getByRole('button', {name: 'Toggle organization menu'});
    await userEvent.click(toggle);
    await userEvent.hover(screen.getByRole('menuitemradio', {name: 'project-b'}));
    await userEvent.keyboard('{ArrowRight}');
    await userEvent.keyboard('{Enter}');
    expect(projectMock).toHaveBeenCalled();
    await screen.findByRole('button', {name: 'Remove Bookmark'});

    expect(
      screen
        .getAllByRole('menuitemradio', {name: /^project-/})
        .map(item => item.textContent)
    ).toEqual(['project-a', 'project-b']);

    // The bookmark button has keyboard focus, so its tooltip takes the first Escape
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument());
    await userEvent.keyboard('{Escape}');
    await userEvent.click(toggle);

    expect(
      screen
        .getAllByRole('menuitemradio', {name: /^project-/})
        .map(item => item.textContent)
    ).toEqual(['project-b', 'project-a']);
  });

  it('keeps the All Projects order while starring from the open submenu', async () => {
    const projects = [
      ProjectFixture({id: '1', slug: 'project-a', isMember: true}),
      ProjectFixture({id: '2', slug: 'project-b', isMember: true}),
    ];
    ProjectsStore.loadInitialData(projects);
    const projectMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project-b/`,
      method: 'PUT',
      body: {...projects[1], isBookmarked: true},
    });
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    const toggle = screen.getByRole('button', {name: 'Toggle organization menu'});
    await userEvent.click(toggle);
    await userEvent.hover(screen.getByRole('menuitem', {name: 'View All Projects'}));
    await screen.findByRole('searchbox', {name: 'Search'});
    const getSubmenu = () =>
      within(
        screen
          .getByRole('searchbox', {name: 'Search'})
          .closest<HTMLElement>('[data-overlay]')!
      );
    const getSubmenuOrder = () =>
      getSubmenu()
        .getAllByRole('menuitemradio', {name: /^project-/})
        .map(item => item.textContent);

    expect(getSubmenuOrder()).toEqual(['project-a', 'project-b']);
    await userEvent.hover(getSubmenu().getByRole('menuitemradio', {name: 'project-b'}));
    await userEvent.keyboard('{ArrowRight}');
    await userEvent.keyboard('{Enter}');
    expect(projectMock).toHaveBeenCalled();
    await getSubmenu().findByRole('button', {name: 'Remove Bookmark'});

    expect(getSubmenuOrder()).toEqual(['project-a', 'project-b']);

    // The bookmark button has keyboard focus, so its tooltip takes the first Escape
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument());
    await userEvent.keyboard('{Escape}');
    await userEvent.keyboard('{Escape}');
    await userEvent.click(toggle);
    await userEvent.hover(screen.getByRole('menuitem', {name: 'View All Projects'}));
    await screen.findByRole('searchbox', {name: 'Search'});

    expect(getSubmenuOrder()).toEqual(['project-b', 'project-a']);
  });

  it('shows the star as busy while the bookmark request is in flight', async () => {
    const project = ProjectFixture({id: '1', slug: 'javascript', isMember: true});
    ProjectsStore.loadInitialData([project]);
    let resolveRequest!: () => void;
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'PUT',
      body: {...project, isBookmarked: true},
      asyncDelay: new Promise<void>(resolve => {
        resolveRequest = resolve;
      }),
    });
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    await userEvent.hover(screen.getByRole('menuitemradio', {name: 'javascript'}));
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('button', {name: 'Bookmark'})).not.toHaveAttribute(
      'aria-busy',
      'true'
    );
    await userEvent.keyboard('{Enter}');

    expect(screen.getByRole('button', {name: 'Remove Bookmark'})).toHaveAttribute(
      'aria-busy',
      'true'
    );

    resolveRequest();
    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Remove Bookmark'})).not.toHaveAttribute(
        'aria-busy',
        'true'
      )
    );
  });

  it('bookmarks a project without navigating away from the settings v3 menu', async () => {
    const project = ProjectFixture({
      id: '1',
      slug: 'javascript',
      isMember: true,
      isBookmarked: true,
    });
    ProjectsStore.loadInitialData([project]);
    const projectMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'PUT',
      body: {...project, isBookmarked: false},
    });
    const {router} = render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    const row = screen.getByRole('menuitemradio', {name: 'javascript'});
    await userEvent.hover(row);
    await userEvent.keyboard('{ArrowRight}');
    const bookmark = screen.getByRole('button', {name: 'Remove Bookmark'});
    expect(bookmark).toHaveFocus();
    await userEvent.keyboard('{Enter}');

    expect(projectMock).toHaveBeenCalled();
    expect(router.location.pathname).not.toBe(
      `/settings/${organization.slug}/projects/${project.slug}/`
    );
    expect(screen.getByRole('menuitem', {name: 'View All Projects'})).toBeInTheDocument();
  });

  it('moves between the settings v3 menu and its submenus with arrow keys', async () => {
    OrganizationsStore.addOrReplace(
      OrganizationFixture({id: '1', name: 'Org 1', slug: 'org-1'})
    );
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'javascript', isMember: true}),
    ]);
    render(<OrganizationDropdown />, {
      organization: OrganizationFixture({...organization, features: ['settings-v3']}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    const switchItem = screen.getByRole('menuitem', {name: 'Switch'});
    // The pointer resting on the trigger must not reopen a submenu that the
    // keyboard closed.
    await userEvent.hover(switchItem);
    await waitFor(() => expect(switchItem).toHaveAttribute('aria-expanded', 'true'));

    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() =>
      expect(screen.getByRole('menuitemradio', {name: /Org 1/})).toHaveFocus()
    );
    await userEvent.keyboard('{ArrowLeft}');
    expect(screen.queryByRole('menuitemradio', {name: /Org 1/})).not.toBeInTheDocument();
    expect(switchItem).toHaveFocus();
    expect(switchItem).toHaveAttribute('aria-expanded', 'false');

    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() =>
      expect(screen.getByRole('menuitemradio', {name: /Org 1/})).toHaveFocus()
    );
    await userEvent.keyboard('{ArrowLeft}');
    expect(switchItem).toHaveFocus();

    const viewAllProjects = screen.getByRole('menuitem', {name: 'View All Projects'});
    // Switch, then the javascript quick-access project, then View All Projects
    await userEvent.keyboard('{ArrowDown}{ArrowDown}');
    expect(viewAllProjects).toHaveFocus();
    await userEvent.keyboard('{ArrowRight}');
    const search = await screen.findByRole('searchbox', {name: 'Search'});
    await waitFor(() => expect(search).toHaveFocus());
    await userEvent.keyboard('{ArrowDown}');
    const project = within(search.closest<HTMLElement>('[data-overlay]')!).getByRole(
      'menuitemradio',
      {name: 'javascript'}
    );
    expect(project).toHaveFocus();
    await userEvent.keyboard('{ArrowLeft}');
    expect(screen.queryByRole('searchbox', {name: 'Search'})).not.toBeInTheDocument();
    expect(viewAllProjects).toHaveFocus();
    expect(
      screen.getByRole('button', {name: 'Toggle organization menu'})
    ).toHaveAttribute('aria-expanded', 'true');
  });

  it('can switch orgs', async () => {
    OrganizationsStore.addOrReplace(
      OrganizationFixture({id: '1', name: 'Org 1', slug: 'org-1'})
    );
    OrganizationsStore.addOrReplace(
      OrganizationFixture({id: '2', name: 'Org 2', slug: 'org-2'})
    );

    render(<OrganizationDropdown />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    await userEvent.hover(screen.getByText('Switch Organization'));

    expect(await screen.findByRole('menuitemradio', {name: /Org 1/})).toHaveAttribute(
      'href',
      '/organizations/org-1/issues/'
    );
    expect(await screen.findByRole('menuitemradio', {name: /Org 2/})).toHaveAttribute(
      'href',
      '/organizations/org-2/issues/'
    );
  });

  it('offers to create an organization when the user only has one', async () => {
    OrganizationsStore.load([organization]);
    ConfigStore.set('features', new Set(['organizations:create']));

    render(<OrganizationDropdown />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    await userEvent.hover(screen.getByText('Switch Organization'));

    expect(
      await screen.findByRole('menuitemradio', {name: 'Create a new organization'})
    ).toHaveAttribute('href', '/organizations/new/');
  });

  it('hides Switch Organization when there is nothing to switch to or create', async () => {
    OrganizationsStore.load([organization]);

    render(<OrganizationDropdown />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));

    expect(screen.getByRole('menuitemradio', {name: 'Members'})).toBeInTheDocument();
    expect(screen.queryByText('Switch Organization')).not.toBeInTheDocument();
  });

  it('Shows inactive orgs in their own section', async () => {
    OrganizationsStore.addOrReplace(
      OrganizationFixture({id: '1', name: 'Org 1', slug: 'org-1'})
    );
    OrganizationsStore.addOrReplace(
      OrganizationFixture({
        id: '2',
        name: 'Deleting org',
        slug: 'org-2',
        status: {id: 'pending_deletion', name: 'pending deletion'},
      })
    );
    OrganizationsStore.addOrReplace(
      OrganizationFixture({
        id: '3',
        name: 'Disabled org',
        slug: 'org-3',
        status: {id: 'disabled', name: 'disabled'},
      })
    );

    render(<OrganizationDropdown />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    await userEvent.hover(screen.getByText('Switch Organization'));

    const separator = await screen.findByRole('separator');
    expect(separator).toBeInTheDocument();

    const inactiveGroup = screen
      .getByRole('menuitemradio', {name: /Disabled org/})
      .closest('[role="group"]');
    if (!(inactiveGroup instanceof HTMLElement)) {
      throw new Error('Expected group of inactive organizations');
    }

    expect(
      within(inactiveGroup).getByRole('menuitemradio', {name: /Deleting org/})
    ).toBeInTheDocument();
    expect(inactiveGroup).not.toContainElement(
      screen.getByRole('menuitemradio', {name: /Org 1/})
    );
  });

  it('clicking project sets referrer in session storage', async () => {
    render(<OrganizationDropdown />, {organization});
    await userEvent.click(screen.getByRole('button', {name: 'Toggle organization menu'}));
    // We use onAction to navigationigate, no href is set:
    expect(screen.getByRole('menuitemradio', {name: 'Projects'})).not.toHaveAttribute(
      'href'
    );
    // onClick should take precedence setting session storage value and navigationigating:
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Projects'}));
    expect(readStorageValue(CUSTOM_REFERRER_KEY, null)).toBe('org-dropdown');
  });
});
