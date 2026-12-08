import {useEffect} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

const notificationTrackingParsers = {
  notification_uuid: parseAsString,
  referrer: parseAsString,
};

/**
 * Notification links carry `referrer` and `notification_uuid` so the backend can record the page
 * load as an engagement with the notification. Many links copy the current query into their target,
 * so leaving them in the URL would carry them onto every page reached from the landing page and
 * count each full page load there as another engagement.
 */
export function useStripNotificationTrackingParams() {
  const [{notification_uuid: notificationUuid}, setParams] = useQueryStates(
    notificationTrackingParsers,
    {history: 'replace'}
  );

  useEffect(() => {
    if (notificationUuid !== null) {
      setParams({notification_uuid: null, referrer: null});
    }
  }, [notificationUuid, setParams]);
}
