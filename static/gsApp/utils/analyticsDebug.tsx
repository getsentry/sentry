import {localStorageWrapper} from 'sentry/utils/localStorage';

type Destination = 'Reload' | 'Amplitude' | 'Amplitude identify' | 'Pendo' | 'Google';

/**
 * Analytics Debug Mode logs at each destination, with the final payload, so
 * the console shows exactly what leaves the browser and where. A skipped send
 * is logged with its reason, because "not sent" is as useful to debug as
 * "sent".
 */
export function logAnalyticsSend(
  destination: Destination,
  eventType: string,
  payload: Record<PropertyKey, unknown>,
  skippedReason?: string
) {
  if (localStorageWrapper.getItem('DEBUG_ANALYTICS') !== '1') {
    return;
  }
  // oxlint-disable-next-line no-console -- Analytics Debug Mode prints to the console by design.
  console.log(
    skippedReason
      ? `%canalytics%c ${destination} skipped (${skippedReason}): %s`
      : `%canalytics%c ${destination}: %s`,
    'background: #6c5fc7; color: white; padding: 0 4px; border-radius: 2px',
    '',
    eventType,
    payload
  );
}
