import {getOverride} from 'sentry/overrideRegistry';
import type {Organization} from 'sentry/types/organization';
import type {Overrides} from 'sentry/types/overrides';

import {logEventWithoutDestinations} from './analyticsDebug';
import {registerAnalyticsEventMap} from './analyticsXRay';

/**
 * Should NOT be used directly. Instead, use makeAnalyticsFunction to generate
 * an analytics function.
 *
 * This lives here (rather than in analytics.tsx) to avoid a circular dependency:
 * analytics.tsx imports makeAnalyticsFunction, and makeAnalyticsFunction calls
 * rawTrackAnalyticsEvent.
 */
const rawTrackAnalyticsEvent: Overrides['analytics:raw-track-event'] = (
  data,
  options
) => {
  const trackEvent = getOverride('analytics:raw-track-event');
  if (trackEvent) {
    trackEvent(data, options);
    return;
  }
  logEventWithoutDestinations(data);
};

type OptionalOrg = {organization: Organization | string | null};
type Options = Parameters<Overrides['analytics:raw-track-event']>[1];

/**
 * Generates functions used to track an event for analytics.
 * Each function can only handle the event types specified by the
 * generic for EventParameters and the events in eventKeyToNameMap.
 * Can make orgnization required with the second generic.
 *
 * Marked free of side effects so a tracker that a chunk imports but never
 * calls is still dropped: registering its event map is only for the X-ray
 * overlay, which has no use for a tracker that cannot fire.
 */
/* @__NO_SIDE_EFFECTS__ */
export function makeAnalyticsFunction<
  EventParameters extends Record<string, Record<string, any>>,
  // This is used to provide a nice curried type for consumers.
  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters
  OrgRequirement extends OptionalOrg = OptionalOrg,
>(eventKeyToNameMap: Record<keyof EventParameters, string | null>) {
  registerAnalyticsEventMap(eventKeyToNameMap);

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

    // only apply options if required to make mock assertions easier
    if (options) {
      rawTrackAnalyticsEvent(params, options);
    } else {
      rawTrackAnalyticsEvent(params);
    }
  };
}
