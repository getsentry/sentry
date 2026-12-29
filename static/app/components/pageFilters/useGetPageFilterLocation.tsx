import {use, useCallback} from 'react';
import {useLocation} from 'react-router';

import {LocationReaderContext} from 'sentry/router/locationReaderContext';

export function useGetPageFilterLocation() {
  const {pathname} = useLocation();
  const readLocation = use(LocationReaderContext);

  return useCallback(() => {
    const current = readLocation();
    return current.pathname === pathname ? current : null;
  }, [pathname, readLocation]);
}
