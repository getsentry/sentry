import {useEffect, useState} from 'react';
import * as Sentry from '@sentry/react';
import {useStore} from 'zustand';

import type {Client} from 'sentry/api';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {AvatarProject, Project} from 'sentry/types/project';

import {getApiUrl} from './api/getApiUrl';
import type {RequestError} from './requestError/requestError';
import {getErrorLogAttributes} from './getErrorLogAttributes';
import {parseLinkHeader} from './parseLinkHeader';
import {useApi} from './useApi';
import {useOrganization} from './useOrganization';

type ProjectPlaceholder = AvatarProject;

type State = {
  /**
   * The error that occurred if fetching failed
   */
  fetchError: null | RequestError;
  /**
   * This is state for when fetching data from API
   */
  fetching: boolean;
  /**
   * Indicates that Project results (from API) are paginated and there are more
   * projects that are not in the initial response
   */
  hasMore: null | boolean;
  /**
   * Reflects whether or not the initial fetch for the requested projects
   * was fulfilled. This accounts for both the store and specifically loaded
   * slugs.
   */
  initiallyLoaded: boolean;
  /**
   * The last query we searched. Used to validate the cursor
   */
  lastSearch: null | string;
  /**
   * The sorted, comma-joined slugs of the last slug fetch that finished
   */
  loadedSlugsKey: null | string;
  /**
   * Pagination
   */
  nextCursor?: null | string;
};

type Result = {
  /**
   * This is an action provided to consumers for them to update the current
   * projects result set using a simple search query.
   *
   * Will always add new options into the store.
   */
  onSearch: (searchTerm: string) => Promise<void>;
  /**
   * When loading specific slugs, placeholder objects will be returned
   */
  placeholders: ProjectPlaceholder[];
  /**
   * The loaded projects list
   */
  projects: Project[];
  /**
   * Allows consumers to force refetch project data.
   */
  reloadProjects: () => Promise<void>;
} & Pick<State, 'fetching' | 'hasMore' | 'fetchError' | 'initiallyLoaded'>;

type Options = {
  /**
   * Number of projects to return when not using `props.slugs`
   */
  limit?: number;
  /**
   * Specify an orgId, overriding the organization in the current context
   */
  orgId?: string;
  /**
   * List of slugs to look for summaries for, this can be from `props.projects`,
   * otherwise fetch from API
   */
  slugs?: string[];
};

type FetchProjectsOptions = {
  cursor?: State['nextCursor'];
  lastSearch?: State['lastSearch'];
  limit?: Options['limit'];
  search?: State['lastSearch'];
  slugs?: string[];
};

/**
 * Helper function to actually load projects
 */
async function fetchProjects(
  api: Client,
  orgId: string,
  {slugs, search, limit, lastSearch, cursor}: FetchProjectsOptions = {}
) {
  const query: {
    collapse: string[];
    all_projects?: number;
    cursor?: typeof cursor;
    per_page?: number;
    query?: string;
  } = {
    // Never return latestDeploys project property from api
    collapse: ['latestDeploys', 'unusedFeatures'],
  };

  if (slugs !== undefined && slugs.length > 0) {
    query.query = slugs.map(slug => `slug:${slug}`).join(' ');
  }

  if (search) {
    query.query = `${query.query ?? ''}${search}`.trim();
  }

  const prevSearchMatches = (!lastSearch && !search) || lastSearch === search;

  if (prevSearchMatches && cursor) {
    query.cursor = cursor;
  }

  if (limit !== undefined) {
    query.per_page = limit;
  }

  let hasMore: null | boolean = false;
  let nextCursor: null | string = null;
  const [data, , resp] = await api.requestPromise(
    getApiUrl('/organizations/$organizationIdOrSlug/projects/', {
      path: {organizationIdOrSlug: orgId},
    }),
    {includeAllArgs: true, query}
  );

  const pageLinks = resp?.getResponseHeader('Link');
  if (pageLinks) {
    const paginationObject = parseLinkHeader(pageLinks);
    hasMore =
      (paginationObject?.next?.results || paginationObject?.previous?.results) ?? null;
    nextCursor = paginationObject?.next?.cursor ?? null;
  }

  return {results: data, hasMore, nextCursor};
}

/**
 * Provides projects from the ProjectsStore
 *
 * This hook also provides a way to select specific project slugs, and search
 * (type-ahead) for more projects that may not be in the project store.
 *
 * NOTE: Currently ALL projects are always loaded, but this hook is designed
 * for future-compat in a world where we do _not_ load all projects.
 */
export function useProjects({limit, slugs, orgId: propOrgId}: Options = {}) {
  const api = useApi();

  const organization = useOrganization({allowNull: true});
  const store = useStore(ProjectsStore);

  const orgId = propOrgId ?? organization?.slug;

  const storeSlugs = new Set(store.projects.map(t => t.slug));
  const slugsToLoad = slugs?.filter(slug => !storeSlugs.has(slug)) ?? [];
  const shouldLoadSlugs = slugsToLoad.length > 0;

  // Compares requested slugs as a set, so callers can pass a new array every render
  const slugsKey = slugs === undefined ? null : [...new Set(slugs)].sort().join(',');

  const [state, setState] = useState<State>({
    initiallyLoaded: !store.loading && !shouldLoadSlugs,
    fetching: false,
    hasMore: null,
    lastSearch: null,
    loadedSlugsKey: null,
    nextCursor: null,
    fetchError: null,
  });

  // Update initiallyLoaded when we finish loading within the projectStore
  const [prevStoreLoading, setPrevStoreLoading] = useState(store.loading);
  if (prevStoreLoading !== store.loading) {
    setPrevStoreLoading(store.loading);
    if (!shouldLoadSlugs && state.initiallyLoaded === store.loading) {
      setState(prev => ({...prev, initiallyLoaded: !store.loading}));
    }
  }

  async function loadProjectsBySlug() {
    if (orgId === undefined) {
      Sentry.logger.error(
        'Cannot use useProjects({slugs}) without an organization in context'
      );
      return;
    }

    setState(prev => ({...prev, fetching: true}));
    try {
      const {results, hasMore, nextCursor} = await fetchProjects(api, orgId, {
        slugs: slugsToLoad,
        limit,
      });

      // Freshly fetched projects replace any cached copies
      ProjectsStore.mergeProjects(results);

      setState(prev => ({
        ...prev,
        hasMore,
        fetching: false,
        initiallyLoaded: true,
        loadedSlugsKey: slugsKey,
        nextCursor,
      }));
    } catch (err) {
      Sentry.logger.error('Failed to fetch projects by slug', getErrorLogAttributes(err));

      setState(prev => ({
        ...prev,
        fetching: false,
        initiallyLoaded: true,
        loadedSlugsKey: slugsKey,
        fetchError: err as RequestError,
      }));
    }
  }

  async function handleSearch(search: string) {
    const {lastSearch} = state;
    const cursor = state.nextCursor;

    if (search === '') {
      return;
    }

    if (orgId === undefined) {
      Sentry.logger.error(
        'Cannot use useProjects.onSearch without an organization in context'
      );
      return;
    }

    setState(prev => ({...prev, fetching: true}));

    try {
      api.clear();
      const {results, hasMore, nextCursor} = await fetchProjects(api, orgId, {
        search,
        limit,
        lastSearch,
        cursor,
      });

      // Only add projects the store doesn't have yet
      const knownIds = new Set(ProjectsStore.getState().projects.map(({id}) => id));
      const newProjects = results.filter((project: Project) => !knownIds.has(project.id));
      if (newProjects.length > 0) {
        ProjectsStore.mergeProjects(newProjects);
      }

      setState(prev => ({
        ...prev,
        hasMore,
        fetching: false,
        lastSearch: search,
        nextCursor,
      }));
    } catch (err) {
      Sentry.logger.error('Failed to search projects', getErrorLogAttributes(err));

      setState(prev => ({...prev, fetching: false, fetchError: err as RequestError}));
    }
  }

  useEffect(() => {
    const knownSlugs = new Set(ProjectsStore.getState().projects.map(t => t.slug));
    const requestedSlugs = slugsKey ? slugsKey.split(',') : [];
    const missingSlugs = requestedSlugs.filter(slug => !knownSlugs.has(slug));
    if (slugsKey === null || missingSlugs.length === 0) {
      return;
    }

    if (orgId === undefined) {
      Sentry.logger.error(
        'Cannot use useProjects({slugs}) without an organization in context'
      );
      return;
    }

    // A response for slugs the hook no longer asks for must not mark the
    // current ones loaded.
    let stale = false;
    fetchProjects(api, orgId, {slugs: missingSlugs, limit}).then(
      ({results, hasMore, nextCursor}) => {
        // Freshly fetched projects replace any cached copies
        ProjectsStore.mergeProjects(results);

        if (stale) {
          return;
        }
        setState(prev => ({
          ...prev,
          hasMore,
          fetching: false,
          initiallyLoaded: true,
          loadedSlugsKey: slugsKey,
          nextCursor,
        }));
      },
      err => {
        Sentry.logger.error(
          'Failed to fetch projects by slug',
          getErrorLogAttributes(err)
        );

        if (stale) {
          return;
        }
        setState(prev => ({
          ...prev,
          fetching: false,
          initiallyLoaded: true,
          loadedSlugsKey: slugsKey,
          fetchError: err as RequestError,
        }));
      }
    );
    return () => {
      stale = true;
    };
  }, [api, limit, orgId, slugsKey]);

  const {fetchError, hasMore} = state;
  // Projects that another loader put in the store need no request of their own
  const initiallyLoaded = state.initiallyLoaded || (!store.loading && !shouldLoadSlugs);
  const fetching =
    state.fetching ||
    (orgId !== undefined && shouldLoadSlugs && state.loadedSlugsKey !== slugsKey);

  const filteredProjects = slugs
    ? store.projects.filter(t => slugs.includes(t.slug))
    : store.projects;

  const placeholders = slugsToLoad.map(slug => ({slug}));

  const result: Result = {
    projects: filteredProjects,
    placeholders,
    fetching: fetching || store.loading,
    initiallyLoaded,
    fetchError,
    hasMore,
    onSearch: handleSearch,
    reloadProjects: loadProjectsBySlug,
  };

  return result;
}
