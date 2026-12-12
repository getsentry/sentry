import {logAnalyticsSend} from 'getsentry/utils/analyticsDebug';

export function trackPendoEvent(eventName: string, data: Record<PropertyKey, unknown>) {
  // make sure we have the tracking function
  if (typeof window.pendo?.track !== 'function') {
    logAnalyticsSend('Pendo', eventName, data, 'Pendo is not loaded');
    return;
  }
  logAnalyticsSend('Pendo', eventName, data);
  // TODO: force all data to lower case field properties
  window.pendo.track(eventName, data);
}
