import {useNavigate} from 'react-router';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {act, fireEvent, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {updateEnvironments, updateProjects} from 'sentry/components/pageFilters/actions';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {
  getPageFilterStorage,
  removePageFiltersStorage,
} from 'sentry/components/pageFilters/persistence';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {useGetPageFilterLocation} from 'sentry/components/pageFilters/useGetPageFilterLocation';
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
    removePageFiltersStorage(organization.slug);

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

  it.each([
    {selected: 'prod', expected: ['prod']},
    {selected: 'staging', expected: []},
  ])(
    'checks $selected against the new URL before the store catches up',
    async ({selected, expected}) => {
      const pathname = '/organizations/org-slug/issues/';
      function Filter() {
        const navigate = useNavigate();
        return (
          <EnvironmentPageFilter
            onChange={() => queueMicrotask(() => navigate('?project=2&statsPeriod=24h'))}
          />
        );
      }
      const {router} = render(
        <PageFiltersContainer>
          <Filter />
        </PageFiltersContainer>,
        {
          organization,
          initialRouterConfig: {
            location: {pathname, query: {project: '1', statsPeriod: '7d'}},
          },
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));
      await userEvent.click(screen.getByRole('row', {name: selected}));
      await act(tick);

      expect(router.location.query).toEqual({
        ...(expected.length ? {environment: selected} : {}),
        project: '2',
        statsPeriod: '24h',
      });
      expect(PageFiltersStore.getState().selection).toMatchObject({
        projects: [2],
        environments: expected,
      });
      expect(getPageFilterStorage(organization.slug).state.environment ?? []).toEqual(
        expected
      );
    }
  );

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

  it.each([
    {selected: ['staging'], next: [], expected: []},
    {selected: ['staging', 'prod'], next: [], expected: ['prod']},
    {selected: ['staging'], next: ['stage'], expected: ['stage']},
  ])(
    'revalidates $selected after switching to a project with $next selected',
    async ({selected, next, expected}) => {
      updateProjects([1], undefined, undefined, {environments: []});

      function Filters() {
        const getLocation = useGetPageFilterLocation();
        const navigate = useNavigate();
        return (
          <EnvironmentPageFilter
            onChange={() => {
              queueMicrotask(() => {
                updateProjects([2], getLocation, navigate, {
                  environments: next,
                  save: true,
                });
              });
            }}
          />
        );
      }

      const {router} = render(<Filters />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/organizations/org-slug/issues/', query: {project: '1'}},
        },
      });

      await userEvent.click(screen.getByRole('button', {name: 'All Envs'}));
      for (const environment of selected) {
        fireEvent.click(screen.getByRole('checkbox', {name: `Select ${environment}`}));
      }
      await userEvent.click(screen.getByRole('button', {name: 'Apply'}));
      await act(async () => tick());

      expect(router.location.query).toEqual(
        expected.length ? {project: '2', environment: expected[0]} : {project: '2'}
      );
      expect(PageFiltersStore.getState().selection).toMatchObject({
        projects: [2],
        environments: expected,
      });
      expect(getPageFilterStorage(organization.slug).state).toMatchObject({
        project: [2],
        environment: expected,
      });
    }
  );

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
    render(<EnvironmentPageFilter />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/issues/', query: {}},
      },
    });

    // Confirm initial selection
    expect(await screen.findByRole('button', {name: 'All Envs'})).toBeInTheDocument();

    // Edit store value
    act(() => updateEnvironments(['prod']));

    // <EnvironmentPageFilter /> is updated
    expect(screen.getByRole('button', {name: 'prod'})).toBeInTheDocument();
  });
});
