import {ConfigStore} from 'sentry/stores/configStore';
import {SENT, skipped, type SendResult} from 'sentry/utils/analytics/analyticsDebug';

export function trackReloadEvent(
  eventType: string,
  data: Record<PropertyKey, unknown>
): SendResult {
  // quit early if analytics is disabled
  if (!ConfigStore.get('enableAnalytics')) {
    return skipped('analytics disabled');
  }
  if (!window.ra) {
    return skipped('not loaded');
  }
  window.ra.event(eventType, data);
  return SENT;
}
