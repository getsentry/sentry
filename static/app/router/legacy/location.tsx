import type {Location as RouterLocation, To} from 'react-router';
import * as Sentry from '@sentry/react';
import type {Location as LegacyLocation, LocationDescriptor, Query} from 'history';

import * as qs from 'sentry/utils/url/qs';

/**
 * Sentry still accepts React Router 3-style destinations with `.query` and
 * exposes parsed `location.query` to callers. These adapters preserve those
 * contracts across router upgrades until callers use native search parameters.
 */
export function legacyLocationDescriptorToTo(path: LocationDescriptor): To {
  if (typeof path === 'string') {
    return path;
  }

  let query = path.query ? {...path.query} : undefined;

  const to: To = {pathname: path.pathname};

  // XXX(epurkhiser): In react router 3 it was possible to include the search
  // query parameters in te pathname field of a LocationDescriptor. You can no
  // longer do this with React Router and it will result in an error
  //
  // > Cannot include a '?' character in a manually specified `to.pathname` field
  //
  // To shim for this, since there may be some hiding around, we can extract
  // out the query string, parse it, and merge it into the path query object.

  if (to.pathname?.endsWith('?')) {
    to.pathname = to.pathname.slice(0, -1);
  }

  if (to.pathname?.includes('?')) {
    const parts = to.pathname.split('?');

    Sentry.logger.info('Got pathname with `?`', {LocationDescriptor: path});

    if (parts.length > 2) {
      Sentry.logger.info(
        'Unexpected number of `?` when shimming search params in pathname for React Router',
        {LocationDescriptor: path}
      );
    }

    const [pathname, search] = parts;

    if (search && path.search) {
      Sentry.logger.info('Got search in pathname and as part of LocationDescriptor', {
        LocationDescriptor: path,
        search,
      });
    }

    to.pathname = pathname;

    if (query) {
      query = {...query, ...qs.parse(search!)};
    } else {
      query = qs.parse(search!);
    }
  }

  if (path.hash) {
    to.hash = path.hash;
  }
  if (path.search) {
    to.search = path.search;
  }
  if (query) {
    const search = qs.stringify(query);
    to.search = search ? `?${search}` : '';
  }

  // XXX(epurkhiser): We ignore the location state param

  return to;
}

type DefaultQuery<T = string> = Record<string, T | T[] | null | undefined>;

/**
 * Translate a native router location to Sentry's legacy history shape.
 */
export function toLegacyLocation<Q extends Query = DefaultQuery>(
  location: RouterLocation
): LegacyLocation<Q> {
  const {pathname, search, hash, state, key} = location;

  return {
    pathname,
    search,
    query: qs.parse(search) as Q,
    hash,
    state,
    key,

    // XXX(epurkhiser): It would be possible to extract this from the
    // React Router history object. But because of how we're shimming it
    // it's a little hard, so for now just mock
    action: 'POP',
  } satisfies LegacyLocation<Q>;
}
