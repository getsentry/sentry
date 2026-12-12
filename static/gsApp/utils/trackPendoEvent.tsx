import {SENT, skipped, type SendResult} from 'sentry/utils/analytics/analyticsDebug';

export function trackPendoEvent(
  eventName: string,
  data: Record<PropertyKey, unknown>
): SendResult {
  // make sure we have the tracking function
  if (typeof window.pendo?.track !== 'function') {
    return skipped('not loaded');
  }
  // TODO: force all data to lower case field properties
  window.pendo.track(eventName, data);
  return SENT;
}
