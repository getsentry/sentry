import {keepPreviousData, skipToken, useQuery} from '@tanstack/react-query';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {Release} from 'sentry/types/release';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Fetches the details of the releases among `rows` in one request, keyed by
 * version. Keeps the previous rows' details while the next ones load.
 */
export function useReleaseDetails(rows: readonly AnnotationItem[]) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const versions = rows.filter(row => row.kind === 'release').map(row => row.title);

  const {data} = useQuery({
    ...apiOptions.as<Release[]>()('/organizations/$organizationIdOrSlug/releases/', {
      path: versions.length ? {organizationIdOrSlug: organization.slug} : skipToken,
      query: {
        project: selection.projects,
        environment: selection.environments,
        query: new MutableSearch('')
          .addFilterValueList('release', versions)
          .formatString(),
        per_page: versions.length,
        // `/releases/` only lists open releases by default, and an empty status
        // turns that filter off, so archived releases get details too.
        status: '',
      },
      headers: {'X-Performance-Optimizations': 'enabled'},
      staleTime: 30_000,
    }),
    placeholderData: keepPreviousData,
  });

  return new Map(data?.map(release => [release.version, release]));
}
