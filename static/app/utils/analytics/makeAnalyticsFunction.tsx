import {getOverride} from 'sentry/overrideRegistry';
import type {Organization} from 'sentry/types/organization';
import type {Overrides} from 'sentry/types/overrides';
import {localStorageWrapper} from 'sentry/utils/localStorage';

/**
 * Should NOT be used directly. Instead, use makeAnalyticsFunction to generate
 * an analytics function.
 *
 * This lives here (rather than in analytics.tsx) to avoid a circular dependency:
 * analytics.tsx imports makeAnalyticsFunction, and makeAnalyticsFunction calls
 * rawTrackAnalyticsEvent.
 */
const rawTrackAnalyticsEvent: Overrides['analytics:raw-track-event'] = (data, options) =>
  getOverride('analytics:raw-track-event')?.(data, options);

const hasAnalyticsDebug = () => localStorageWrapper.getItem('DEBUG_ANALYTICS') === '1';

type OptionalOrg = {organization: Organization | string | null};
type Options = Parameters<Overrides['analytics:raw-track-event']>[1];

/**
 * Tracks an event whose Amplitude name is still being fetched. Should only be
 * used by `trackAnalytics`.
 *
 * The override gets the event right away, so it can send what only needs the
 * event key and record the state of the page, and sends the rest once
 * `pendingEventName` resolves.
 */
export function trackAnalyticsWithPendingEventName(
  eventKey: string,
  pendingEventName: Promise<string | null>,
  analyticsParams: Record<string, any> & OptionalOrg,
  options: Options
) {
  if (hasAnalyticsDebug()) {
    // eslint-disable-next-line no-console
    console.log('analyticsEvent', {eventKey, ...analyticsParams});
  }

  rawTrackAnalyticsEvent(
    {eventKey, eventName: null, pendingEventName, ...analyticsParams},
    options
  );
}

/**
 * Generates functions used to track an event for analytics.
 * Each function can only handle the event types specified by the
 * generic for EventParameters and the events in eventKeyToNameMap.
 * Can make orgnization required with the second generic.
 */
export function makeAnalyticsFunction<
  EventParameters extends Record<string, Record<string, any>>,
  // This is used to provide a nice curried type for consumers.
  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters
  OrgRequirement extends OptionalOrg = OptionalOrg,
>(eventKeyToNameMap: Record<keyof EventParameters, string | null>) {
  /**
   * Function used for analytics of specifc types determined from factory function
   * Uses the current session ID or generates a new one if startSession == true.
   * An analytics session corresponds to a single action funnel such as installation.
   * Tracking by session allows us to track individual funnel attempts for a single user.
   */
  return <EventKey extends keyof EventParameters & string>(
    eventKey: EventKey,
    analyticsParams: EventParameters[EventKey] & OrgRequirement,
    options?: Options
  ) => {
    const eventName = eventKeyToNameMap[eventKey];
    const params = {eventKey, eventName, ...analyticsParams};

    if (hasAnalyticsDebug()) {
      // eslint-disable-next-line no-console
      console.log('analyticsEvent', params);
    }

    // only apply options if required to make mock assertions easier
    if (options) {
      rawTrackAnalyticsEvent(params, options);
    } else {
      rawTrackAnalyticsEvent(params);
    }
  };
}
