import {use, useMemo} from 'react';
import {useNavigate} from 'react-router';

import {
  LocationReaderContext,
  type LocationReader,
} from 'sentry/router/locationReaderContext';
import type {navigateIfQueryChanged} from 'sentry/utils/navigateIfQueryChanged';

export type PageFilterNavigate = Parameters<typeof navigateIfQueryChanged>[0] & {
  getCurrentLocation?: LocationReader;
};

export function usePageFilterNavigate(): PageFilterNavigate {
  const navigate = useNavigate();
  const getCurrentLocation = use(LocationReaderContext);

  return useMemo(() => {
    const navigateTo: PageFilterNavigate = (to, options) => navigate(to, options);
    return Object.assign(navigateTo, {getCurrentLocation});
  }, [getCurrentLocation, navigate]);
}
