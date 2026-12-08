/**
 * Notification links carry `referrer` and `notification_uuid` so the backend can record the page
 * load as an engagement with the notification. Many links copy the current query into their target,
 * so leaving them in the URL would carry them onto every page reached from the landing page and
 * count each full page load there as another engagement.
 *
 * The backend has already read them by the time the app boots, so this removes them before the
 * router reads the URL.
 */
export function stripNotificationTrackingParams() {
  const url = new URL(window.location.href);
  if (!url.searchParams.has('notification_uuid')) {
    return;
  }
  url.searchParams.delete('notification_uuid');
  url.searchParams.delete('referrer');
  window.history.replaceState(window.history.state, '', url);
}
