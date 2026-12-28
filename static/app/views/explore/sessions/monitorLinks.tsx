import type {Organization} from 'sentry/types/organization';
import {makeMonitorCreateSettingsPathname} from 'sentry/views/detectors/pathnames';

import type {HealthMarker} from './types';

/**
 * The new-monitor form for a session health monitor, prefilled through its
 * draft: an alert on this marker's rate, or an SLO.
 */
export function makeSessionHealthMonitorTarget(
  organization: Organization,
  draft: Record<string, string>,
  projectId?: number | null
) {
  return {
    pathname: makeMonitorCreateSettingsPathname(organization.slug),
    query: {
      detectorType: 'session_health',
      draft: JSON.stringify(draft),
      ...(projectId ? {project: String(projectId)} : {}),
    },
  };
}

/**
 * Alert on a marker: a classifier's marker alerts on its classifier rate,
 * which is out of the sessions it looked at.
 */
export function makeMarkerAlertTarget(organization: Organization, marker: HealthMarker) {
  const draft: Record<string, string> =
    marker.source === 'classifier'
      ? {
          metric: 'classifier_rate',
          classifier: marker.id.replace(/^classifier:/, ''),
          name: marker.name,
        }
      : {metric: 'marker_rate', markerId: marker.id, name: marker.name};
  return makeSessionHealthMonitorTarget(organization, draft, marker.projectId);
}

/**
 * Whether a marker can back an alert: saved and default session markers and
 * classifiers. Conversation markers and markers only kept in this browser can't.
 */
export function canAlertOnMarker(marker: HealthMarker) {
  return marker.kind !== 'conversation' && !marker.id.startsWith('local-');
}
