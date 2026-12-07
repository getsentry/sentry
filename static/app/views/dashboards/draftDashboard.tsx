import omit from 'lodash/omit';
import {parseAsJson} from 'nuqs';
import {z} from 'zod';

import {EMPTY_DASHBOARD} from './data';
import {assignDefaultLayout, assignTempId, getInitialColumnDepths} from './layoutUtils';
import type {DashboardDetails, Widget} from './types';
import {cloneDashboard} from './utils';

// The URL fragment is never sent to the server, so the payload stays out of
// request logs.
const DRAFT_DASHBOARD_HASH_PARAM = 'dashboard';

// Only the shape the create flow relies on is checked. Saving runs the full
// dashboard serializer on the server.
const parseAsDraftDashboard = parseAsJson(
  z.looseObject({widgets: z.array(z.looseObject({}))})
);

type DraftDashboardResult =
  | {dashboard: DashboardDetails; status: 'valid'}
  | {status: 'invalid'};

/**
 * Reads a draft dashboard from a `#dashboard=<base64url JSON>` URL fragment.
 * The JSON has the same shape as the dashboard details API response, so a
 * dashboard generated outside Sentry opens as an unsaved copy. Returns null
 * when the URL has no draft.
 */
export function getDraftDashboardFromHash(hash: string): DraftDashboardResult | null {
  const encoded = new URLSearchParams(hash.replace(/^#/, '')).get(
    DRAFT_DASHBOARD_HASH_PARAM
  );
  if (!encoded) {
    return null;
  }

  let json: string;
  try {
    json = decodeBase64Url(encoded);
  } catch {
    return {status: 'invalid'};
  }

  const data = parseAsDraftDashboard.parse(json);
  if (!data) {
    return {status: 'invalid'};
  }

  // Drop the fields that tie the payload to a saved dashboard, so saving
  // creates a new one.
  const dashboard = omit(data as unknown as DashboardDetails, [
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
    status: 'valid',
    dashboard: {
      ...cloneDashboard(EMPTY_DASHBOARD),
      ...dashboard,
      widgets: assignDefaultLayout(widgets, getInitialColumnDepths()),
    },
  };
}

function decodeBase64Url(encoded: string): string {
  const binary = atob(encoded.replace(/-/g, '+').replace(/_/g, '/'));
  return new TextDecoder().decode(Uint8Array.from(binary, char => char.charCodeAt(0)));
}
