import type {LocationDescriptorObject} from 'history';
import omit from 'lodash/omit';

import type {Organization} from 'sentry/types/organization';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {Tab, TabPaths} from 'sentry/views/issueDetails/types';

const SEER_QUERY_PARAMS = ['seerDrawer', 'seerDrawerAction'];

export function makeSeerPathname(organization: Organization, groupId: string) {
  return normalizeUrl(
    `/organizations/${organization.slug}/issues/${groupId}/${TabPaths[Tab.AUTOFIX]}`
  );
}

interface SeerLocationOptions {
  groupId: string;
  organization: Organization;
  /** Autofix action to run on arrival, e.g. 'retry_code_changes'. */
  action?: string;
  /** Extra query params to carry over, e.g. the current page filters. */
  query?: Record<string, unknown>;
}

/**
 * Single source of truth for "take me to Seer for this issue": the issue's
 * autofix tab. `seerDrawerAction` is read straight off the location by the
 * autofix cards.
 */
export function makeSeerLocation({
  organization,
  groupId,
  action,
  query,
}: SeerLocationOptions): LocationDescriptorObject {
  return {
    pathname: makeSeerPathname(organization, groupId),
    // The seer params are derived here, so a caller forwarding the current
    // location cannot drag a stale copy of them along.
    query: {
      ...omit(query, SEER_QUERY_PARAMS),
      ...(action ? {seerDrawerAction: action} : {}),
    },
  };
}
