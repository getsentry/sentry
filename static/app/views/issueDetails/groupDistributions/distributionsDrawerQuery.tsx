import type {Location, LocationDescriptorObject} from 'history';
import {parseAsString, useQueryState} from 'nuqs';

import {
  makeIssueDrawerLocation,
  makeIssueDrawerUrl,
} from 'sentry/views/issueDetails/issueDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

/**
 * Query params owned by the distributions drawer. `tagKey` opens a single tag
 * or feature flag. All of them are cleared when the drawer closes.
 */
export const distributionsDrawerQueryParsers = {
  tagKey: parseAsString,
  tagDrawerSort: parseAsString,
  tagDrawerCursor: parseAsString,
  tab: parseAsString,
  flagDrawerCursor: parseAsString,
};

/**
 * The tag or feature flag open in the distributions drawer, if any.
 */
export function useDistributionsDrawerTagKey(): string | undefined {
  const [tagKey] = useQueryState('tagKey', distributionsDrawerQueryParsers.tagKey);
  return tagKey ?? undefined;
}

/**
 * A location that opens the distributions drawer on top of the page in
 * `location`. Without `tagKey`, it opens the list of all tags or flags.
 */
export function makeDistributionsDrawerLocation({
  location,
  query,
  tagKey,
}: {
  location: Pick<Location, 'pathname' | 'query'>;
  query?: Record<string, string | undefined>;
  tagKey?: string;
}): LocationDescriptorObject {
  return makeIssueDrawerLocation({
    drawer: IssueDrawer.DISTRIBUTIONS,
    location,
    query: {...query, tagKey},
  });
}

/**
 * The issue details URL with the distributions drawer open, for links from
 * outside the issue.
 */
export function makeDistributionsDrawerUrl({
  issueUrl,
  tagKey,
}: {
  issueUrl: string;
  tagKey?: string;
}): string {
  return makeIssueDrawerUrl({
    drawer: IssueDrawer.DISTRIBUTIONS,
    issueUrl,
    query: {tagKey},
  });
}
