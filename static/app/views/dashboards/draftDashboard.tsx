import isPlainObject from 'lodash/isPlainObject';
import omit from 'lodash/omit';

import {EMPTY_DASHBOARD} from './data';
import {assignDefaultLayout, assignTempId, getInitialColumnDepths} from './layoutUtils';
import type {DashboardDetails, Widget} from './types';
import {cloneDashboard} from './utils';

// The URL fragment is never sent to the server, so the payload stays out of
// request logs.
const DRAFT_DASHBOARD_HASH_PARAM = 'dashboard';

/**
 * Reads a draft dashboard from a `#dashboard=<base64url JSON>` URL fragment.
 * The JSON has the same shape as the dashboard details API response, so a
 * dashboard generated outside Sentry opens as an unsaved copy.
 */
export function getDraftDashboardFromHash(hash: string): DashboardDetails | null {
  const encoded = new URLSearchParams(hash.replace(/^#/, '')).get(
    DRAFT_DASHBOARD_HASH_PARAM
  );
  if (!encoded) {
    return null;
  }

  let data: unknown;
  try {
    data = JSON.parse(decodeBase64Url(encoded));
  } catch {
    return null;
  }

  if (!isPlainObject(data) || !Array.isArray((data as DashboardDetails).widgets)) {
    return null;
  }

  // Drop the fields that tie the payload to a saved dashboard, so saving
  // creates a new one.
  const dashboard = omit(data as DashboardDetails, [
    'id',
    'dateCreated',
    'createdBy',
    'permissions',
    'isFavorited',
    'prebuiltId',
  ]);
  const widgets = dashboard.widgets.map((widget: Widget) =>
    assignTempId(omit(widget, ['id', 'dashboardId']))
  );

  return {
    ...cloneDashboard(EMPTY_DASHBOARD),
    ...dashboard,
    widgets: assignDefaultLayout(widgets, getInitialColumnDepths()),
  };
}

function decodeBase64Url(encoded: string): string {
  const binary = atob(encoded.replace(/-/g, '+').replace(/_/g, '/'));
  return new TextDecoder().decode(Uint8Array.from(binary, char => char.charCodeAt(0)));
}
