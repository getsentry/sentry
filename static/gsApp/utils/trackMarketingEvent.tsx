import {ConfigStore} from 'sentry/stores/configStore';
import {
  logAnalyticsEvent,
  SENT,
  skipped,
  type SendResult,
} from 'sentry/utils/analytics/analyticsDebug';

/**
 * Sends without a debug entry, for callers that print one entry covering every
 * destination of the event.
 */
export function sendMarketingEvent(
  event_type: string,
  options?: {event_label?: string}
): SendResult {
  // quit early if analytics is disabled
  if (!ConfigStore.get('enableAnalytics')) {
    return skipped('analytics disabled');
  }

  // Without the Google scripts the calls below only queue (a `ga` stub keeps
  // its calls in `ga.q` until analytics.js replaces it), so report a skip.
  const isLoaded =
    typeof window.gtag === 'function' ||
    (typeof window.ga === 'function' && !window.ga.q);

  // Google
  window.ga =
    window.ga ||
    function (...args: any[]) {
      (window.ga.q = window.ga.q || []).push(args);
    };
  window.ga.l = Date.now();
  window.ga('send', {
    hitType: 'event',
    eventCategory: 'User',
    eventAction: event_type,
    eventLabel: options?.event_label,
  });

  // GA4
  window.gtag?.('event', event_type, {
    event_category: 'User',
    event_label: options?.event_label,
  });
  return isLoaded ? SENT : skipped('not loaded');
}

export function trackMarketingEvent(
  event_type: string,
  options?: {event_label?: string}
) {
  const result = sendMarketingEvent(event_type, options);
  logAnalyticsEvent({
    eventName: event_type,
    properties: {event_category: 'User', event_label: options?.event_label},
    results: {Google: result},
  });
}
