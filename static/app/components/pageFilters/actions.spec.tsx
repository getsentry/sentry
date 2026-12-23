import {useNavigate} from 'react-router';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {RouterFixture} from 'sentry-fixture/routerFixture';
import {UserFixture} from 'sentry-fixture/user';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {act, cleanup, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {localStorageWrapper} from 'sentry/utils/localStorage';

import {
  exceedsDatetimeLimits,
  initializeUrlState,
  updateDateTime,
  updateEnvironments,
  updatePersistence,
  updateProjects,
} from './actions';
import {PageFilterAdjustmentReason} from './adjustments';
import * as PageFilterPersistence from './persistence';
import {PageFiltersStore} from './store';
import {useGetPageFilterLocation} from './useGetPageFilterLocation';

jest.mock('sentry/utils/localStorage');

const {organization, projects} = initializeOrg({
  projects: [
    {id: '1', slug: 'project-1', environments: ['prod', 'staging']},
    {id: '2', slug: 'project-2', environments: ['prod', 'stage']},
  ],
});

describe('PageFilters ActionCreators', () => {
  beforeEach(() => {
    jest.spyOn(PageFiltersStore, 'updateProjects');
    jest.clearAllMocks();
    OrganizationStore.onUpdate(organization, {replace: true});
    ConfigStore.set('user', UserFixture());
  });

  describe('initializeUrlState', () => {
    let router: ReturnType<typeof RouterFixture>;
    let navigate: jest.Mock;
    let initializeSpy: jest.SpiedFunction<typeof PageFiltersStore.onInitializeUrlState>;
    const key = `global-selection:${organization.slug}`;

    beforeEach(() => {
      initializeSpy = jest
        .spyOn(PageFiltersStore, 'onInitializeUrlState')
        .mockImplementation();
      router = RouterFixture();
      navigate = jest.fn();
      localStorageWrapper.setItem(key, JSON.stringify({environments: [], projects: [1]}));
    });

    afterEach(() => {
      initializeSpy.mockRestore();
    });

    it('loads from local storage when no query params and filters are pinned', () => {
      localStorageWrapper.setItem(
        key,
        JSON.stringify({
          environments: [],
          projects: [1],
          pinnedFilters: ['projects', 'environments'],
        })
      );
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      expect(localStorageWrapper.getItem).toHaveBeenCalledWith(
        `global-selection:${organization.slug}`
      );
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({environments: [], projects: [1]}),
        true,
        {}
      );
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({search: '?project=1'}),
        {replace: true}
      );
    });

    it('does not load from local storage when no query params and `skipLoadLastUsed` is true', () => {
      jest.spyOn(localStorageWrapper, 'getItem');
      initializeUrlState({
        organization,
        location: router.location,
        skipLoadLastUsed: true,
        memberProjects: projects,
        nonMemberProjects: [],
        navigate,
      });

      expect(localStorageWrapper.getItem).not.toHaveBeenCalled();
    });

    it('does not update local storage (persist) when `shouldPersist` is false', () => {
      jest.clearAllMocks();
      jest
        .spyOn(localStorageWrapper, 'getItem')
        .mockReturnValueOnce(
          JSON.stringify({environments: [], projects: [], pinnedFilters: ['projects']})
        );

      initializeUrlState({
        organization,
        location: router.location,
        shouldPersist: false,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({environments: [], projects: []}),
        false,
        {}
      );

      // `onInitializeUrlState` is being spied on, so PageFiltersStore wasn't actually
      // updated. We need to call `updatePersistence` manually.
      updatePersistence(false);

      updateProjects([1], () => router.location, navigate, {save: true});

      expect(localStorageWrapper.setItem).not.toHaveBeenCalled();
    });

    it('does not change dates with no query params or defaultSelection', () => {
      initializeUrlState({
        organization,
        location: LocationFixture({
          pathname: router.location.pathname,
          query: {project: '1'},
        }),
        memberProjects: projects,
        nonMemberProjects: [],
        navigate,
      });
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({
          datetime: {start: null, end: null, period: '14d', utc: null},
        }),
        true,
        {}
      );
    });

    it('does changes to default dates with defaultSelection and no query params', () => {
      initializeUrlState({
        organization,
        location: LocationFixture({
          pathname: router.location.pathname,
          query: {project: '1'},
        }),
        memberProjects: projects,
        nonMemberProjects: [],
        defaultSelection: {datetime: {period: '3h', utc: null, start: null, end: null}},
        navigate,
      });
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({
          datetime: {start: null, end: null, period: '3h', utc: null},
        }),
        true,
        {}
      );
    });

    it('uses query params statsPeriod over defaults', () => {
      initializeUrlState({
        organization,
        location: LocationFixture({
          pathname: router.location.pathname,
          query: {statsPeriod: '1h', project: '1'},
        }),
        memberProjects: projects,
        nonMemberProjects: [],
        defaultSelection: {datetime: {period: '24h', utc: null, start: null, end: null}},
        navigate,
      });
      // Navigate is not called because URL already has the correct query params
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({
          datetime: expect.objectContaining({period: '1h'}),
          projects: [1],
        }),
        true,
        {}
      );
    });

    it('uses absolute dates over defaults', () => {
      initializeUrlState({
        organization,
        location: LocationFixture({
          pathname: router.location.pathname,
          query: {start: '2020-03-22T00:53:38', end: '2020-04-21T00:53:38', project: '1'},
        }),
        memberProjects: projects,
        nonMemberProjects: [],
        defaultSelection: {datetime: {period: '24h', utc: null, start: null, end: null}},
        navigate,
      });
      // Navigate is not called because URL already has the correct query params
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({
          datetime: expect.objectContaining({
            start: expect.any(Date),
            end: expect.any(Date),
          }),
          projects: [1],
        }),
        true,
        {}
      );
    });

    it('does not load from local storage when there are query params', () => {
      initializeUrlState({
        organization,
        location: LocationFixture({
          pathname: router.location.pathname,
          query: {project: '1'},
        }),
        memberProjects: projects,
        nonMemberProjects: [],
        navigate,
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        {
          datetime: {start: null, end: null, period: '14d', utc: null},
          projects: [1],
          environments: [],
        },
        true,
        {}
      );
    });

    it('does not invalidate all projects from query params', () => {
      initializeUrlState({
        organization,
        location: LocationFixture({
          pathname: router.location.pathname,
          query: {project: '-1'},
        }),
        memberProjects: projects,
        nonMemberProjects: [],
        navigate,
      });
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        {
          datetime: {start: null, end: null, period: '14d', utc: null},
          projects: [-1],
          environments: [],
        },
        true,
        {}
      );
    });

    it('does not add non-pinned filters to query for pages with new page filters', () => {
      // Mock storage to have a saved value
      const pageFilterStorageMock = jest
        .spyOn(PageFilterPersistence, 'getPageFilterStorage')
        .mockReturnValueOnce({
          state: {
            project: [1],
            environment: [],
            start: null,
            end: null,
            period: '14d',
            utc: null,
          },
          pinnedFilters: new Set(),
        });

      // Initialize state with a page that shouldn't restore from local storage
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      // Confirm that query params are not restored from local storage
      expect(navigate).not.toHaveBeenCalled();

      pageFilterStorageMock.mockRestore();
    });

    it('auto-selects the single non-member project when user has no member projects', () => {
      const nonMemberProject = ProjectFixture({isMember: false});
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: [],
        nonMemberProjects: [nonMemberProject],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [parseInt(nonMemberProject.id, 10)]}),
        true,
        {
          projects: {
            reason: PageFilterAdjustmentReason.SINGLE_PROJECT_AUTO_SELECTED,
            projectSlug: nonMemberProject.slug,
          },
        }
      );
    });

    it('defaults to all projects when user has no member projects but has multiple accessible projects', () => {
      const nonMemberProject1 = ProjectFixture({id: '10', isMember: false});
      const nonMemberProject2 = ProjectFixture({id: '11', isMember: false});
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: [],
        nonMemberProjects: [nonMemberProject1, nonMemberProject2],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [-1]}),
        true,
        {projects: {reason: PageFilterAdjustmentReason.NO_MEMBER_PROJECTS}}
      );
    });

    it('does not set all projects when user has no member projects but is active superuser', () => {
      const superuserOrg = OrganizationFixture({access: ['org:superuser']});
      ConfigStore.set('user', UserFixture({isSuperuser: true}));
      OrganizationStore.onUpdate(superuserOrg, {replace: true});

      // When there is only one accessible project, it is auto-selected even for superusers
      const nonMemberProject = ProjectFixture({isMember: false});
      initializeUrlState({
        organization: superuserOrg,
        location: router.location,
        navigate,
        memberProjects: [],
        nonMemberProjects: [nonMemberProject],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [parseInt(nonMemberProject.id, 10)]}),
        true,
        {
          projects: {
            reason: PageFilterAdjustmentReason.SINGLE_PROJECT_AUTO_SELECTED,
            projectSlug: nonMemberProject.slug,
          },
        }
      );
    });

    it('auto-selects the single project when the organization only has one', () => {
      const singleProject = ProjectFixture({id: '42', isMember: true});
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: [singleProject],
        nonMemberProjects: [],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [42]}),
        true,
        {
          projects: {
            reason: PageFilterAdjustmentReason.SINGLE_PROJECT_AUTO_SELECTED,
            projectSlug: singleProject.slug,
          },
        }
      );
    });

    it('records an adjustment when inaccessible projects are dropped from the URL', () => {
      initializeUrlState({
        organization,
        location: {pathname: router.location.pathname, search: '?project=1&project=999'},
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [1]}),
        true,
        {projects: {reason: PageFilterAdjustmentReason.INVALID_PROJECTS}}
      );
    });

    it('keeps only the last adjustment when a filter is adjusted twice', () => {
      // Dropping the inaccessible project empties the selection, which then
      // falls back to All Projects. Only the fallback describes the result.
      initializeUrlState({
        organization,
        location: {pathname: router.location.pathname, search: '?project=999'},
        navigate,
        memberProjects: [],
        nonMemberProjects: [
          ProjectFixture({id: '10', isMember: false}),
          ProjectFixture({id: '11', isMember: false}),
        ],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [-1]}),
        true,
        {projects: {reason: PageFilterAdjustmentReason.NO_MEMBER_PROJECTS}}
      );
    });

    it('drops project adjustments when a forced project replaces the selection', () => {
      const singleProject = ProjectFixture({id: '42', isMember: true});
      const forced = ProjectFixture({id: '7', slug: 'forced-project'});

      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: [singleProject],
        nonMemberProjects: [],
        shouldForceProject: true,
        forceProject: forced,
      });

      // The single-project auto-select is overwritten by the forced project, so
      // explaining it would describe a selection that isn't in effect.
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [7]}),
        true,
        {}
      );
    });

    it('records an adjustment when nonexistent environments are dropped from the URL', () => {
      initializeUrlState({
        organization,
        location: {
          pathname: router.location.pathname,
          search: '?environment=prod&environment=nope&project=1',
        },
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({environments: ['prod']}),
        true,
        {environments: {reason: PageFilterAdjustmentReason.INVALID_ENVIRONMENTS}}
      );
    });

    it('records an adjustment for each filter that was adjusted', () => {
      initializeUrlState({
        organization,
        location: {
          pathname: router.location.pathname,
          search: '?environment=prod&environment=nope&project=1&project=999',
        },
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: [1], environments: ['prod']}),
        true,
        {
          projects: {reason: PageFilterAdjustmentReason.INVALID_PROJECTS},
          environments: {reason: PageFilterAdjustmentReason.INVALID_ENVIRONMENTS},
        }
      );
    });

    it('records an adjustment when the date range exceeds maxPickableDays', () => {
      initializeUrlState({
        organization,
        location: {pathname: router.location.pathname, search: '?statsPeriod=90d'},
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
        maxPickableDays: 30,
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({datetime: expect.objectContaining({period: '30d'})}),
        true,
        {datetime: {reason: PageFilterAdjustmentReason.MAX_PICKABLE_DAYS, days: 30}}
      );
    });

    it('records an adjustment when the date range exceeds maxDateRange', () => {
      initializeUrlState({
        organization,
        location: {pathname: router.location.pathname, search: '?statsPeriod=90d'},
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
        maxPickableDays: 90,
        maxDateRange: 7,
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({datetime: expect.objectContaining({period: '7d'})}),
        true,
        {datetime: {reason: PageFilterAdjustmentReason.MAX_DATE_RANGE, days: 7}}
      );
    });

    it('does not auto-select when there are multiple projects', () => {
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({projects: []}),
        true,
        {}
      );
    });

    it('uses pinned filters for pages with new page filters', () => {
      // Mock storage to have a saved/pinned value
      const pageFilterStorageMock = jest
        .spyOn(PageFilterPersistence, 'getPageFilterStorage')
        .mockReturnValueOnce({
          state: {
            project: [1],
            environment: ['prod'],
            start: null,
            end: null,
            period: '7d',
            utc: null,
          },
          pinnedFilters: new Set(['environments', 'datetime', 'projects']),
        });

      // Initialize state with a page that uses pinned filters
      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
      });

      // Confirm that only environment is restored from local storage
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({search: '?environment=prod&project=1&statsPeriod=7d'}),
        {replace: true}
      );

      pageFilterStorageMock.mockRestore();
    });

    it('fallbacks to global state with storageNamespace empty', () => {
      const storageNamespace = 'insights:frontend';
      const insightsKey = `global-selection:${storageNamespace}:${organization.slug}`;
      const globalKey = `global-selection:${organization.slug}`;

      localStorageWrapper.setItem(
        globalKey,
        JSON.stringify({
          environments: [],
          projects: [1],
          pinnedFilters: ['datetime', 'projects', 'environments'],
          start: null,
          end: null,
          period: '30d',
          utc: null,
        })
      );

      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
        storageNamespace,
      });
      expect(localStorageWrapper.getItem).toHaveBeenCalledWith(insightsKey);
      expect(localStorageWrapper.getItem).toHaveBeenCalledWith(globalKey);

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({
          environments: [],
          projects: [1],
          datetime: {period: '30d', start: null, end: null, utc: null},
        }),
        true,
        {}
      );
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({search: '?project=1&statsPeriod=30d'}),
        {replace: true}
      );
    });

    it('uses global datetime with storageNamespace', () => {
      const storageNamespace = 'insights:frontend';
      const insightsKey = `global-selection:${storageNamespace}:${organization.slug}`;
      const globalKey = `global-selection:${organization.slug}`;
      localStorageWrapper.setItem(
        insightsKey,
        JSON.stringify({
          environments: [],
          projects: [],
          pinnedFilters: ['datetime'],
          start: null,
          end: null,
          period: '14d',
          utc: null,
        })
      );

      localStorageWrapper.setItem(
        globalKey,
        JSON.stringify({
          environments: [],
          projects: [],
          pinnedFilters: ['datetime'],
          start: null,
          end: null,
          period: '30d',
          utc: null,
        })
      );

      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
        storageNamespace,
      });
      expect(localStorageWrapper.getItem).toHaveBeenCalledWith(insightsKey);
      expect(localStorageWrapper.getItem).toHaveBeenCalledWith(globalKey);

      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({
          environments: [],
          projects: [],
          datetime: {period: '30d', start: null, end: null, utc: null},
        }),
        true,
        {}
      );
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({search: '?statsPeriod=30d'}),
        {replace: true}
      );
    });

    it('retrieves filters from a separate key when storageNamespace is provided', () => {
      const insightsKey = `global-selection:insights:${organization.slug}`;
      localStorageWrapper.setItem(
        insightsKey,
        JSON.stringify({
          environments: [],
          projects: [1],
          pinnedFilters: ['projects', 'environments'],
        })
      );

      initializeUrlState({
        organization,
        location: router.location,
        navigate,
        memberProjects: projects,
        nonMemberProjects: [],
        storageNamespace: 'insights',
      });

      expect(localStorageWrapper.getItem).toHaveBeenCalledWith(insightsKey);
      expect(PageFiltersStore.onInitializeUrlState).toHaveBeenCalledWith(
        expect.objectContaining({environments: [], projects: [1]}),
        true,
        {}
      );
      expect(navigate).toHaveBeenCalledWith(
        expect.objectContaining({search: '?project=1'}),
        {replace: true}
      );
    });
  });

  it('keeps stacked filter changes when the date replaces the current entry', () => {
    const {result, router} = renderHookWithProviders(
      () => ({
        getProjectLocation: useGetPageFilterLocation(),
        getEnvironmentLocation: useGetPageFilterLocation(),
        getDateLocation: useGetPageFilterLocation(),
        navigate: useNavigate(),
      }),
      {
        initialRouterConfig: {
          location: {
            pathname: '/test/',
            query: {project: '1', environment: 'dev', statsPeriod: '7d', tab: 'events'},
          },
        },
      }
    );
    const {getProjectLocation, getEnvironmentLocation, getDateLocation, navigate} =
      result.current;

    act(() => {
      updateProjects([2], getProjectLocation, navigate, {environments: []});
      updateEnvironments(['prod'], getEnvironmentLocation, navigate);
      updateDateTime({period: '24h'}, getDateLocation, navigate, {replace: true});
    });

    expect(router.location.query).toEqual({
      project: '2',
      environment: 'prod',
      statsPeriod: '24h',
      tab: 'events',
    });
    expect(router.historyAction).toBe('REPLACE');
    router.navigate(-1);
    expect(router.location.query).toEqual({
      project: '2',
      statsPeriod: '7d',
      tab: 'events',
    });
  });

  it('keeps the saved defaults after a temporary project change', async () => {
    localStorageWrapper.clear();
    const params = {
      organization,
      memberProjects: projects,
      nonMemberProjects: [],
      navigate: jest.fn(),
    };
    initializeUrlState({...params, location: LocationFixture({pathname: '/first/'})});
    updateProjects([1], undefined, undefined, {save: true, environments: ['prod']});
    updateProjects([2], undefined, undefined, {save: false, environments: []});
    updateDateTime({period: '24h', start: null, end: null}, undefined, undefined, {
      save: true,
    });
    await tick();

    PageFiltersStore.reset();
    initializeUrlState({...params, location: LocationFixture({pathname: '/second/'})});
    expect(PageFiltersStore.getState().selection).toMatchObject({
      projects: [1],
      environments: ['prod'],
      datetime: {period: '24h'},
    });
  });

  it('saves explicit environments when the project stays the same', () => {
    PageFiltersStore.reset();
    updatePersistence(true);
    updateProjects([1], undefined, undefined, {environments: ['prod']});
    updateProjects([1], undefined, undefined, {environments: [], save: true});
    expect(
      PageFilterPersistence.getPageFilterStorage(organization.slug).state
    ).toMatchObject({project: [1], environment: []});
  });

  it('ignores a delayed environment change from a previous view', () => {
    const {result, router} = renderHookWithProviders(
      () => ({getLocation: useGetPageFilterLocation(), navigate: useNavigate()}),
      {initialRouterConfig: {location: {pathname: '/first/'}}}
    );
    const {getLocation, navigate} = result.current;
    router.navigate('/second/?project=2&environment=prod');
    act(() => {
      updatePersistence(true);
      updateEnvironments(['prod'], undefined, undefined, {save: true});
    });

    act(() => updateEnvironments(['stage'], getLocation, navigate, {save: true}));

    expect(router.location.pathname).toBe('/second/');
    expect(
      PageFilterPersistence.getPageFilterStorage(organization.slug).state.environment
    ).toEqual(['prod']);
    expect(PageFiltersStore.getState().selection.environments).toEqual(['prod']);
  });

  describe('updateProjects()', () => {
    it('updates', () => {
      updateProjects([1, 2]);
      expect(PageFiltersStore.updateProjects).toHaveBeenCalledWith([1, 2], null);
    });

    it('updates history when queries are different', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {project: '2'}}),
      }).location;
      // this can be passed w/ `project` as an array (e.g. multiple projects being selected)
      // however react-router will treat it as a string if there is only one param
      updateProjects([1], () => location, nav);

      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '?project=1', hash: ''},
        {replace: undefined}
      );
    });
    it('does not update history when queries are the same', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {project: '1'}}),
      }).location;
      // this can be passed w/ `project` as an array (e.g. multiple projects
      // being selected) however react-router will treat it as a string if
      // there is only one param
      updateProjects([1], () => location, nav);

      expect(nav).not.toHaveBeenCalled();
    });

    it('updates history when queries are different with replace', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {project: '2'}}),
      }).location;
      updateProjects([1], () => location, nav, {replace: true});

      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '?project=1', hash: ''},
        {replace: true}
      );
    });

    it('does not update history when queries are the same with replace', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {project: '1'}}),
      }).location;
      updateProjects([1], () => location, nav, {replace: true});

      expect(nav).not.toHaveBeenCalled();
    });

    it('preserves the environment when updating projects without an environment update', () => {
      const nav = jest.fn();
      const location = LocationFixture({
        pathname: '/test/',
        query: {project: '1', environment: 'prod', statsPeriod: '7d'},
      });

      updateProjects([2], () => location, nav, {replace: true});

      expect(nav).toHaveBeenCalledWith(
        {
          pathname: '/test/',
          search: '?environment=prod&project=2&statsPeriod=7d',
          hash: '',
        },
        {replace: true}
      );
    });

    it('clears environments when explicitly updating them with projects', () => {
      const nav = jest.fn();
      const location = LocationFixture({
        pathname: '/test/',
        query: {project: '1', environment: 'prod'},
      });

      updateProjects([2], () => location, nav, {environments: []});

      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '?project=2', hash: ''},
        {replace: undefined}
      );
    });

    it('does not override an absolute date selection', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({
          pathname: '/test/',
          query: {project: '1', start: '2020-03-22T00:53:38', end: '2020-04-21T00:53:38'},
        }),
      }).location;
      updateProjects([2], () => location, nav, {replace: true});

      expect(nav).toHaveBeenCalledWith(
        {
          pathname: '/test/',
          search: '?end=2020-04-21T00%3A53%3A38&project=2&start=2020-03-22T00%3A53%3A38',
          hash: '',
        },
        {replace: true}
      );
    });
  });

  describe('updateEnvironments()', () => {
    it('updates single', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {environment: 'test'}}),
      }).location;
      updateEnvironments(['new-env'], () => location, nav);

      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '?environment=new-env', hash: ''},
        {replace: undefined}
      );
    });

    it('updates multiple', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {environment: 'test'}}),
      }).location;
      updateEnvironments(['new-env', 'another-env'], () => location, nav);

      expect(nav).toHaveBeenCalledWith(
        {
          pathname: '/test/',
          search: '?environment=new-env&environment=another-env',
          hash: '',
        },
        {replace: undefined}
      );
    });

    it('removes environment', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {environment: 'test'}}),
      }).location;
      updateEnvironments(null, () => location, nav);
      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '', hash: ''},
        {replace: undefined}
      );
    });

    it('does not override an absolute date selection', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({
          pathname: '/test/',
          query: {
            environment: 'test',
            start: '2020-03-22T00:53:38',
            end: '2020-04-21T00:53:38',
          },
        }),
      }).location;
      updateEnvironments(['new-env'], () => location, nav, {replace: true});

      expect(nav).toHaveBeenCalledWith(
        {
          pathname: '/test/',
          search:
            '?end=2020-04-21T00%3A53%3A38&environment=new-env&start=2020-03-22T00%3A53%3A38',
          hash: '',
        },
        {replace: true}
      );
    });
  });

  describe('updateDateTime()', () => {
    it('updates statsPeriod when there is no existing stats period', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {}}),
      }).location;
      updateDateTime({period: '24h'}, () => location, nav);

      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '?statsPeriod=24h', hash: ''},
        {replace: undefined}
      );
    });

    it('updates statsPeriod when there is an existing stats period', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {statsPeriod: '14d'}}),
      }).location;
      updateDateTime({period: '24h'}, () => location, nav);

      expect(nav).toHaveBeenCalledWith(
        {pathname: '/test/', search: '?statsPeriod=24h', hash: ''},
        {replace: undefined}
      );
    });

    it('changes to absolute date', () => {
      const nav = jest.fn();
      const location = RouterFixture({
        location: LocationFixture({pathname: '/test/', query: {statsPeriod: '24h'}}),
      }).location;
      updateDateTime(
        {start: '2020-03-22T00:53:38', end: '2020-04-21T00:53:38'},
        () => location,
        nav
      );

      expect(nav).toHaveBeenCalledWith(
        {
          pathname: '/test/',
          search: '?end=2020-04-21T00%3A53%3A38&start=2020-03-22T00%3A53%3A38',
          hash: '',
        },
        {replace: undefined}
      );
    });
  });

  describe('exceedsDatetimeLimits()', () => {
    const now = new Date('2026-10-19T12:00:00Z').getTime();

    beforeEach(() => {
      jest.useFakeTimers().setSystemTime(now);
    });

    afterEach(() => {
      try {
        cleanup();
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
    });

    function datetime(start: string, end = '2026-10-10T00:00:00Z') {
      return {period: null, utc: null, start, end};
    }

    it('returns false when a period equals maxPickableDays', () => {
      expect(
        exceedsDatetimeLimits({period: '30d', utc: null, start: null, end: null}, 30)
      ).toBe(false);
    });

    it('returns true when a period exceeds maxPickableDays', () => {
      expect(
        exceedsDatetimeLimits({period: '31d', utc: null, start: null, end: null}, 30)
      ).toBe(true);
    });

    it('returns false when a range starts less than a day before the window', () => {
      expect(exceedsDatetimeLimits(datetime('2026-09-18T12:00:00Z'), 30)).toBe(false);
    });

    it('returns true when a range starts more than a day before the window', () => {
      expect(exceedsDatetimeLimits(datetime('2026-09-18T11:59:00Z'), 30)).toBe(true);
    });

    it('returns true when a range is longer than maxDateRange', () => {
      expect(exceedsDatetimeLimits(datetime('2026-10-01T00:00:00Z'), 30, 7)).toBe(true);
    });
  });
});
