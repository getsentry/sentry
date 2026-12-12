import * as Amplitude from '@amplitude/analytics-browser';

import {ConfigStore} from 'sentry/stores/configStore';

import {logAnalyticsSend} from 'getsentry/utils/analyticsDebug';

// keep track of the last org id so we can update the group if it changes
let lastOrganizationId: number | null = null;

export function trackAmplitudeEvent(
  event_type: string,
  organization_id: number | null | undefined,
  data: Record<PropertyKey, unknown>,
  eventOptions?: {time?: number}
) {
  // quit early if analytics is disabled
  if (!ConfigStore.get('enableAnalytics')) {
    logAnalyticsSend('Amplitude', event_type, data, 'enableAnalytics is off');
    return;
  }
  // Amplitude is only initialized for authenticated users, see analyticsInitUser
  const user = ConfigStore.get('user');
  if (!user) {
    logAnalyticsSend('Amplitude', event_type, data, 'no user');
    return;
  }
  Amplitude.setUserId(user.id);

  // Most of the time an event will be in the context of an org, and if so, we must attach
  // the org to the event to make amplitude's org-reporting work. To reduce the possibility
  // of error we require the caller to be explicit about the org. To intentionally not record
  // an org, organization_id can be set to null.
  if (organization_id === undefined) {
    logAnalyticsSend('Amplitude', event_type, data, 'no organization_id');
    return;
  }

  // if the org id has changed, we need to update the group
  if (organization_id !== lastOrganizationId) {
    Amplitude.setGroup('organization_id', organization_id?.toString() || '');
    lastOrganizationId = organization_id;
  }
  logAnalyticsSend('Amplitude', event_type, {...data, organization_id});
  Amplitude.track(event_type, data, eventOptions);
}
