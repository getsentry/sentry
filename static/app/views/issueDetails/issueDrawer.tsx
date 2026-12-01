import type {Location, LocationDescriptorObject} from 'history';
import {parseAsStringEnum} from 'nuqs';

import type {OverlayLocation} from '@sentry/scraps/overlayContext';

import {IssueDrawer} from './types';

/**
 * The query param that opens a drawer on issue details. Each drawer adds its
 * own params on top of this one.
 */
export const issueDrawerQueryParsers = {
  drawer: parseAsStringEnum(Object.values(IssueDrawer)),
};

/**
 * Close the drawer once the URL no longer asks for it. Other changes, such as
 * pagination in the drawer, keep it open. Issue details closes its drawers
 * itself when it moves to another issue.
 */
export function shouldCloseIssueDrawer({
  drawer,
  nextLocation,
}: {
  drawer: IssueDrawer;
  nextLocation: OverlayLocation;
}): boolean {
  return nextLocation.query.drawer !== drawer;
}

/**
 * A location that opens `drawer` on top of the page in `location`, or on top
 * of `pathname` when given.
 */
export function makeIssueDrawerLocation({
  drawer,
  location,
  pathname,
  query,
}: {
  drawer: IssueDrawer;
  location: Pick<Location, 'pathname' | 'query'>;
  pathname?: string;
  query?: Record<string, string | undefined>;
}): LocationDescriptorObject {
  return {
    pathname: pathname ?? location.pathname,
    query: {...location.query, ...query, drawer},
  };
}

/**
 * The issue details URL with `drawer` open, for links from outside the issue.
 */
export function makeIssueDrawerUrl({
  drawer,
  issueUrl,
  query,
}: {
  drawer: IssueDrawer;
  issueUrl: string;
  query?: Record<string, string | undefined>;
}): string {
  const params = new URLSearchParams({drawer});
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined) {
      params.set(key, value);
    }
  }
  return `${issueUrl}?${params.toString()}`;
}
