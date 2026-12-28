import type {Organization} from 'sentry/types/organization';
import {localStorageWrapper} from 'sentry/utils/localStorage';

/**
 * Each destination reports what it did with an event, so the caller can print
 * one debug entry per event. A skip has its reason because "not sent" is as
 * useful to debug as "sent".
 */
export type SendResult = {status: 'sent'} | {reason: string; status: 'skipped'};

export const SENT: SendResult = {status: 'sent'};

export function skipped(reason: string): SendResult {
  return {status: 'skipped', reason};
}

function isAnalyticsDebugEnabled() {
  return localStorageWrapper.getItem('DEBUG_ANALYTICS') === '1';
}

function formatResult(destination: string, result: SendResult | undefined) {
  if (!result) {
    return `${destination}: unknown`;
  }
  return result.status === 'sent'
    ? `${destination}: sent`
    : `${destination}: skipped (${result.reason})`;
}

/**
 * Analytics Debug Mode prints one entry per event: the union of properties the
 * destinations receive, and what each destination did with it.
 */
export function logAnalyticsEvent({
  eventKey,
  eventName,
  properties,
  results,
}: {
  properties: Record<PropertyKey, unknown>;
  results: Record<string, SendResult>;
  eventKey?: string;
  eventName?: string | null;
}) {
  if (!isAnalyticsDebugEnabled()) {
    return;
  }
  const event = [eventKey, eventName && `"${eventName}"`].filter(Boolean).join(' ');
  const destinations = Object.keys(results);
  const summary = destinations.length
    ? destinations
        .map(destination => formatResult(destination, results[destination]))
        .join(', ')
    : 'not sent (no analytics destinations)';
  // oxlint-disable-next-line no-console -- Analytics Debug Mode prints to the console by design.
  console.log(
    '%canalytics%c %s %c%s',
    'background: #6c5fc7; color: white; padding: 0 4px; border-radius: 2px',
    'font-weight: bold',
    event,
    'font-weight: normal; color: gray',
    summary,
    properties
  );
}

/**
 * Self-hosted builds register no analytics destinations, but the debug entry
 * still shows that an event fired and with which params.
 */
export function logEventWithoutDestinations({
  eventKey,
  eventName,
  organization,
  ...params
}: {
  [key: string]: unknown;
  eventKey: string | undefined;
  eventName: string | null;
  organization?: Organization | string | null;
}) {
  logAnalyticsEvent({
    eventKey,
    eventName,
    properties: {
      organization_id:
        organization && typeof organization === 'object' ? organization.id : organization,
      ...params,
    },
    results: {},
  });
}
