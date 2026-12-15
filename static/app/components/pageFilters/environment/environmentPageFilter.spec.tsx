import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {act, fireEvent, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {updateEnvironments} from 'sentry/components/pageFilters/actions';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';

import {EnvironmentPageFilter} from './environmentPageFilter';

const organization = OrganizationFixture({features: ['open-membership']});
const projects = [
  ProjectFixture({id: '1', slug: 'project-1', environments: ['prod', 'staging']}),
  ProjectFixture({id: '2', slug: 'project-2', environments: ['prod', 'stage']}),
];

describe('EnvironmentPageFilter', () => {
  beforeEach(() => {
    OrganizationStore.init();

    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {start: null, end: null, period: '14d', utc: null},
    });

    OrganizationStore.onUpdate(organization, {replace: true});
    ProjectsStore.loadInitialData(projects);
  });

  it('renders & handles single selection', async () => {
    const {router} = render(<EnvironmentPageFilter />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/issues/', query: {}},
      },
    });

    // Open menu
    await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));

    // Environments from all selected projects were combined into a list
    expect(screen.getByRole('row', {name: 'prod'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'stage'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'staging'})).toBeInTheDocument();

    // Select only "prod"
    await userEvent.click(screen.getByRole('row', {name: 'prod'}));

    // Trigger label & router is updated
    expect(screen.getByRole('button', {name: 'prod'})).toBeInTheDocument();
    expect(router.location.query).toEqual(expect.objectContaining({environment: 'prod'}));
  });

  it('preserves project and date changes made before an environment selection is applied', async () => {
    const pathname = '/organizations/org-slug/issues/';
    const {router} = render(
      <EnvironmentPageFilter
        onChange={() => router.navigate(`${pathname}?project=2&statsPeriod=24h`)}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {pathname, query: {project: '1', statsPeriod: '7d'}},
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));
    await userEvent.click(screen.getByRole('row', {name: 'prod'}));

    expect(router.location.query).toEqual({
      environment: 'prod',
      project: '2',
      statsPeriod: '24h',
    });
  });

  it('drops a delayed environment selection after leaving the page', async () => {
    const pathname = '/organizations/org-slug/issues/';
    const nextPathname = '/organizations/org-slug/releases/';
    const {router} = render(
      <EnvironmentPageFilter onChange={() => router.navigate(nextPathname)} />,
      {organization, initialRouterConfig: {location: {pathname}}}
    );

    await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));
    await userEvent.click(screen.getByRole('row', {name: 'prod'}));
    await act(tick);

    expect(router.location).toMatchObject({pathname: nextPathname, search: ''});
    expect(PageFiltersStore.getState().selection.environments).toEqual([]);
  });

  it('handles multiple selection', async () => {
    const {router} = render(<EnvironmentPageFilter />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/issues/', query: {}},
      },
    });

    // Open menu
    await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));

    // Select prod & stage by clicking on their checkboxes
    fireEvent.click(screen.getByRole('checkbox', {name: 'Select prod'}));
    fireEvent.click(screen.getByRole('checkbox', {name: 'Select stage'}));

    // Click "Apply"
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

    // Trigger button & router are updated
    expect(screen.getByRole('button', {name: 'prod, stage'})).toBeInTheDocument();
    expect(router.location.query).toEqual(
      expect.objectContaining({environment: ['prod', 'stage']})
    );
  });

  it('handles reset', async () => {
    const onReset = jest.fn();
    const {router} = render(<EnvironmentPageFilter onReset={onReset} />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/issues/', query: {}},
      },
    });

    // Open the menu, select project-1
    await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));
    await userEvent.click(screen.getByRole('row', {name: 'prod'}));
    expect(router.location.query).toEqual(expect.objectContaining({environment: 'prod'}));

    // Open menu again & click "Reset"
    await userEvent.click(screen.getByRole('button', {name: 'prod'}));
    await userEvent.click(screen.getByRole('button', {name: 'Reset'}));

    // Trigger button was updated, onReset was called
    expect(screen.getByRole('button', {name: 'All Envs'})).toBeInTheDocument();
    expect(onReset).toHaveBeenCalled();
  });

  it('responds to page filter changes, async e.g. from back button nav', async () => {
    const navigate = jest.fn();

    render(<EnvironmentPageFilter />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/issues/', query: {}},
      },
    });

    // Confirm initial selection
    expect(await screen.findByRole('button', {name: 'All Envs'})).toBeInTheDocument();

    // Edit store value
    act(() =>
      updateEnvironments(
        ['prod'],
        LocationFixture({pathname: '/organizations/org-slug/issues/', query: {}}),
        navigate
      )
    );

    // <EnvironmentPageFilter /> is updated
    expect(screen.getByRole('button', {name: 'prod'})).toBeInTheDocument();
  });
});
