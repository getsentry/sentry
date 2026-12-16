import * as Amplitude from '@amplitude/analytics-browser';

import {ConfigStore} from 'sentry/stores/configStore';
import {SENT, skipped, type SendResult} from 'sentry/utils/analytics/analyticsDebug';

// keep track of the last org id so we can update the group if it changes
let lastOrganizationId: number | null = null;

export function trackAmplitudeEvent(
  event_type: string,
  organization_id: number | null | undefined,
  data: Record<PropertyKey, unknown>,
  eventOptions?: {time?: number}
): SendResult {
  // quit early if analytics is disabled
  if (!ConfigStore.get('enableAnalytics')) {
    return skipped('analytics disabled');
  }
  // analyticsInitUser never initializes Amplitude without a key, so a track
  // call would only sit in Amplitude's queue.
  if (!ConfigStore.get('getsentry.amplitudeApiKey')) {
    return skipped('not loaded');
  }
  // Amplitude is only initialized for authenticated users, see analyticsInitUser
  const user = ConfigStore.get('user');
  if (!user) {
    return skipped('no user');
  }
  Amplitude.setUserId(user.id);

  // Most of the time an event will be in the context of an org, and if so, we must attach
  // the org to the event to make amplitude's org-reporting work. To reduce the possibility
  // of error we require the caller to be explicit about the org. To intentionally not record
  // an org, organization_id can be set to null.
  if (organization_id === undefined) {
    return skipped('no organization_id');
  }

  // if the org id has changed, we need to update the group
  if (organization_id !== lastOrganizationId) {
    Amplitude.setGroup('organization_id', organization_id?.toString() || '');
    lastOrganizationId = organization_id;
  }
  Amplitude.track(event_type, data, eventOptions);
  return SENT;
}
