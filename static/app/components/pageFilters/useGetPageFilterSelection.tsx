import {useCallback} from 'react';
import {useLocation} from 'react-router';
import isEqual from 'lodash/isEqual';

import * as qs from 'sentry/utils/url/qs';

import {getStateFromQuery} from './parse';
import {PageFiltersStore} from './store';
import {useGetPageFilterLocation} from './useGetPageFilterLocation';

export function useGetPageFilterSelection() {
  const {search} = useLocation();
  const getLocation = useGetPageFilterLocation();

  return useCallback(() => {
    const location = getLocation();
    if (!location) {
      return null;
    }

    const {projects, environments} = PageFiltersStore.getState().selection;
    if (location.search === search) {
      return {location, projects, environments};
    }

    // A navigation can commit before PageFiltersContainer syncs the store.
    // Keep store-only defaults for filters the navigation didn't change.
    const rendered = getStateFromQuery(qs.parse(search));
    const current = getStateFromQuery(qs.parse(location.search));
    return {
      location,
      projects: isEqual(rendered.project, current.project)
        ? projects
        : (current.project ?? []),
      environments: isEqual(rendered.environment, current.environment)
        ? environments
        : (current.environment ?? []),
    };
  }, [getLocation, search]);
}
