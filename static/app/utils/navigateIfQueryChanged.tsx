import type {Location, NavigateOptions, Path} from 'react-router';

import * as qs from './url/qs';
import type {QueryValue} from './queryString';

interface NavigateTarget {
  query: Readonly<Record<string, QueryValue>>;
  hash?: string;
  pathname?: string;
}

export function navigateIfQueryChanged(
  navigate: (to: Path, options?: NavigateOptions) => void,
  location: Pick<Location, 'pathname' | 'search'>,
  target: NavigateTarget,
  options?: NavigateOptions
): void {
  const search = qs.stringifySearch(target.query);
  if (search !== qs.stringifySearch(qs.parse(location.search))) {
    navigate(
      {pathname: target.pathname ?? location.pathname, search, hash: target.hash ?? ''},
      options
    );
  }
}
