import type {Organization} from 'sentry/types/organization';
import type {QueryValue} from 'sentry/utils/queryString';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {
  cleanReleaseCursors,
  ReleasesDrawerFields,
} from 'sentry/views/explore/releases/drawer/utils';

const RELEASES_BASE_PATHNAME = 'explore/releases';

export function makeReleasesPathname({
  path,
  organization,
}: {
  organization: Organization;
  path: '/' | `/${string}/`;
}) {
  return normalizeUrl(
    `/organizations/${organization.slug}/${RELEASES_BASE_PATHNAME}${path}`
  );
}

export function makeReleaseDrawerPathname({
  query,
  release,
  projectId,
  source,
}: {
  query: Readonly<Record<string, QueryValue>>;
  release: string;
  source: string;
  projectId?: string | string[] | null;
}) {
  return {
    query: {
      ...cleanReleaseCursors(query),
      [ReleasesDrawerFields.DRAWER]: 'show',
      [ReleasesDrawerFields.RELEASE]: release,
      [ReleasesDrawerFields.RELEASE_PROJECT_ID]: projectId,
      [ReleasesDrawerFields.SOURCE]: source,
    },
  };
}
