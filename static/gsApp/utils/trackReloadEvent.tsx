import {ConfigStore} from 'sentry/stores/configStore';

import {logAnalyticsSend} from 'getsentry/utils/analyticsDebug';

export function trackReloadEvent(eventType: string, data: Record<PropertyKey, unknown>) {
  // quit early if analytics is disabled
  if (!ConfigStore.get('enableAnalytics')) {
    logAnalyticsSend('Reload', eventType, data, 'enableAnalytics is off');
    return;
  }
  if (!window.ra) {
    logAnalyticsSend('Reload', eventType, data, 'Reload is not loaded');
    return;
  }
  logAnalyticsSend('Reload', eventType, data);
  window.ra.event(eventType, data);
}
