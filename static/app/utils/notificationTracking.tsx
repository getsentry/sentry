import {useEffect} from 'react';

import {useLocation} from './useLocation';
import {useNavigate} from './useNavigate';

type NotificationTrackingState = {notificationUuid?: string};

/**
 * Notification links carry `referrer` and `notification_uuid` so the backend can record the page
 * load as an engagement with the notification. Many links copy the current query into their target,
 * so leaving them in the URL would carry them onto every page reached from the landing page and
 * count each full page load there as another engagement. The UUID moves into the history entry's
 * state so the landing page can still attribute its own analytics to the notification.
 */
export function useStripNotificationTrackingParams() {
  const location = useLocation();
  const navigate = useNavigate();
  const notificationUuid = location.query.notification_uuid;

  useEffect(() => {
    if (typeof notificationUuid !== 'string') {
      return;
    }
    const {
      referrer: _referrer,
      notification_uuid: _notificationUuid,
      ...query
    } = location.query;
    const state: NotificationTrackingState = {...location.state, notificationUuid};
    navigate({...location, query}, {replace: true, state});
  }, [location, navigate, notificationUuid]);
}

/**
 * The UUID of the notification that the current page was opened from.
 */
export function useNotificationUuid(): string | undefined {
  const location = useLocation();
  const fromQuery = location.query.notification_uuid;
  if (typeof fromQuery === 'string') {
    return fromQuery;
  }
  const state: unknown = location.state;
  if (
    typeof state === 'object' &&
    state !== null &&
    'notificationUuid' in state &&
    typeof state.notificationUuid === 'string'
  ) {
    return state.notificationUuid;
  }
  return undefined;
}
