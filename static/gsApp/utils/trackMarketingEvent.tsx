import {ConfigStore} from 'sentry/stores/configStore';

import {logAnalyticsSend} from 'getsentry/utils/analyticsDebug';

export function trackMarketingEvent(
  event_type: string,
  options?: {event_label?: string}
) {
  // quit early if analytics is disabled
  const payload = {event_category: 'User', event_label: options?.event_label};
  if (!ConfigStore.get('enableAnalytics')) {
    logAnalyticsSend('Google', event_type, payload, 'enableAnalytics is off');
    return;
  }
  logAnalyticsSend('Google', event_type, payload);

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
}
