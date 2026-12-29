import {GroupSearchViewFixture} from 'sentry-fixture/groupSearchView';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {IssueListContainer} from 'sentry/views/issueList';

import {IssueSortOptions} from './utils';

describe('IssueListContainer', () => {
  const defaultProps = {children: <div>Foo</div>};

  const organization = OrganizationFixture({
    access: ['org:read', 'project:read', 'event:read'],
  });

  const initialRouterConfig = {
    location: {pathname: '/organizations/org-slug/issues/views/100/'},
    route: '/organizations/:orgId/issues/views/:viewId/',
  };

  const mockGroupSearchView = GroupSearchViewFixture({id: '100'});

  it('shows a permission message to billing-only users', () => {
    PageFiltersStore.init();

    render(<IssueListContainer {...defaultProps} />, {
      organization: OrganizationFixture({access: ['org:billing']}),
      initialRouterConfig: {location: {pathname: '/organizations/org-slug/issues/'}},
    });

    expect(screen.getByText("You don't have access to this feature")).toBeInTheDocument();
  });

  describe('issue views', () => {
    beforeEach(() => {
      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'first', environments: ['prod']}),
        ProjectFixture({id: '2', slug: 'second', environments: ['dev']}),
        ProjectFixture({id: '3', slug: 'third', environments: ['qa']}),
      ]);
      PageFiltersStore.init();
      PageFiltersStore.onInitializeUrlState({
        projects: [2],
        environments: ['dev'],
        datetime: {start: null, end: null, period: '14d', utc: null},
      });

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/group-search-views/100/',
        body: mockGroupSearchView,
      });

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/group-search-views/100/visit/',
        method: 'POST',
      });
    });

    it('marks the current issue view as seen', async () => {
      const mockUpdateLastVisited = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/group-search-views/100/visit/',
        method: 'POST',
        body: {},
      });

      render(<IssueListContainer {...defaultProps} />, {
        organization,
        initialRouterConfig,
      });

      await screen.findByText('Foo');

      expect(mockUpdateLastVisited).toHaveBeenCalledTimes(1);
    });

    it('keeps the filters when reloading a copied view URL', async () => {
      const filters = {
        project: ['2', '3'],
        environment: ['dev', 'qa'],
        statsPeriod: '24h',
        query: 'is:ignored',
        sort: 'freq',
      };
      const first = render(<IssueListContainer {...defaultProps} />, {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {...initialRouterConfig.location, query: filters},
        },
      });
      await screen.findByText('Foo');
      const {pathname, search} = first.router.location;
      first.unmount();

      PageFiltersStore.onInitializeUrlState({
        projects: [1],
        environments: ['prod'],
        datetime: {start: null, end: null, period: '30d', utc: null},
      });
      const {router} = render(<IssueListContainer {...defaultProps} />, {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {pathname: pathname + search},
        },
      });

      await screen.findByText('Foo');
      expect(router.location.query).toEqual(filters);
      expect(PageFiltersStore.getState().selection).toMatchObject({
        projects: [2, 3],
        environments: ['dev', 'qa'],
        datetime: {period: '24h'},
      });
    });

    it('preserves a project override after a blank repeated project parameter', async () => {
      const search = '?project&project=2';
      const {router} = render(<IssueListContainer {...defaultProps} />, {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {pathname: initialRouterConfig.location.pathname + search},
        },
      });

      await screen.findByText('Foo');

      expect(router.location.search).toBe(search);
      expect(PageFiltersStore.getState().selection.projects).toEqual([2]);
    });

    it('restores saved filters when the search is cleared on the same view', async () => {
      const {router} = render(<IssueListContainer {...defaultProps} />, {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {project: '3', environment: 'qa', statsPeriod: '24h'},
          },
        },
      });

      await screen.findByText('Foo');
      expect(PageFiltersStore.getState().selection).toMatchObject({
        projects: [3],
        environments: ['qa'],
        datetime: {period: '24h'},
      });

      router.navigate({search: ''});

      await waitFor(() => {
        expect(PageFiltersStore.getState().selection).toMatchObject({
          projects: [1],
          environments: ['prod'],
          datetime: {period: '7d'},
        });
      });
      expect(router.location.pathname).toBe(initialRouterConfig.location.pathname);
      expect(router.historyAction).toBe('REPLACE');
    });

    it('restores saved filters instead of the previous page filters on a bare view URL', async () => {
      const {router} = render(<IssueListContainer {...defaultProps} />, {
        organization,
        initialRouterConfig,
      });

      await screen.findByText('Foo');

      // The router updates before React commits the new location, and the store
      // only syncs on that commit, so wait for the store rather than the URL.
      await waitFor(() => {
        expect(PageFiltersStore.getState().selection).toMatchObject({
          projects: [1],
          environments: ['prod'],
          datetime: {period: '7d'},
        });
      });
      expect(router.location.query).toEqual({
        project: '1',
        environment: 'prod',
        sort: IssueSortOptions.DATE,
        statsPeriod: '7d',
        query: 'is:unresolved',
      });
    });
  });
});
