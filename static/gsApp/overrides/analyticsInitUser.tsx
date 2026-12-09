import * as Sentry from '@sentry/react';
import {createLoader, parseAsJson} from 'nuqs';

import {ConfigStore} from 'sentry/stores/configStore';
import type {User} from 'sentry/types/user';
import {toArray} from 'sentry/utils/array/toArray';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';
import {parseAsSingleScalar} from 'sentry/utils/url/parseAsSingleScalar';

import {withAmplitude} from 'getsentry/utils/amplitude';
import {trackMarketingEvent} from 'getsentry/utils/trackMarketingEvent';

const MARKETING_EVENT_SESSION_KEY = 'marketing_event_recorded';

type MarketingEvent = {event_name: string; event_label?: string};

// Checked by hand: a schema library is not worth loading on every page for this.
function isMarketingEvent(event: unknown): event is MarketingEvent {
  if (typeof event !== 'object' || event === null) {
    return false;
  }
  const {event_name, event_label} = event as Record<string, unknown>;
  return (
    typeof event_name === 'string' &&
    event_name.length > 0 &&
    (event_label === undefined || typeof event_label === 'string')
  );
}

const parseAsMarketingEvents = parseAsJson(toArray);

const loadAnalyticsQuery = createLoader({
  frontend_events: parseAsSingleScalar,
  referrer: parseAsSingleScalar,
});

/**
 * This function initializes the user for analytics (Amplitude)
 * It also handles other initialization logic for analytics like sending
 * events to Google Analytics and storing the previous_referrer into local storage
 */
export function analyticsInitUser(user: User) {
  const {frontend_events, referrer} = loadAnalyticsQuery(window.location.search);
  // store the referrer in sessionStorage so we know what it was when the user
  // navigates to another page
  if (referrer) {
    sessionStorageWrapper.setItem('previous_referrer', referrer);
  }
  // quit early if analytics is disabled
  if (!ConfigStore.get('enableAnalytics')) {
    return;
  }

  const amplitudeKey = ConfigStore.get('getsentry.amplitudeApiKey');
  if (!amplitudeKey) {
    return;
  }

  // pass in timestamps from this moment instead of letting Amplitude determine
  // them, since it loads lazily
  const time = Date.now();
  const lastAppPageLoad = new Date(time).toISOString();

  withAmplitude(Amplitude => {
    Amplitude.init(amplitudeKey, undefined, {
      logLevel: Amplitude.Types.LogLevel.None,
      minIdLength: 1,
      attribution: {disabled: false},
      trackingOptions: {city: false, ip_address: false, dma: false},
    });

    // Most of our in-app amplitude logging happens on the backend, whereas anonymous user tracking
    // happens in the JS SDK. This means when a user signs up, we need to somehow link their
    // anonymous activity with their in-app activity. Logging a dummy event from the JS SDK in-app
    // accomplishes that.
    const identify = new Amplitude.Identify();
    const identifyObj = identify
      .set('user_id', user.id)
      .set('lastAppPageLoad', lastAppPageLoad)
      .set(
        'isInternalUser',
        user.identities.some(ident => ident.organization?.slug === 'sentry') ||
          user.emails.some(email => email.email?.endsWith('sentry.io')) || // Has a sentry.io email
          user.isSuperuser // Has an identity for the Sentry organization.
      );

    Amplitude.identify(identifyObj, {time});
  });

  // the backend can send any arbitrary marketing events
  if (frontend_events) {
    // if we've already recorded this event for this session, we don't need to record it again
    // this helps prevent duplicate events from mulitiple refreshes
    if (sessionStorageWrapper.getItem(MARKETING_EVENT_SESSION_KEY) === frontend_events) {
      return;
    }
    try {
      const events = parseAsMarketingEvents.parse(frontend_events);
      if (events === null) {
        throw new Error('Invalid frontend_events JSON');
      }
      events.forEach(event => {
        if (!isMarketingEvent(event)) {
          // eslint-disable-next-line no-console
          console.warn('Invalid frontend_events event', event);
          return;
        }
        const {event_name, event_label} = event;
        trackMarketingEvent(event_name, {event_label});
      });
    } catch (err) {
      Sentry.captureException(err);
    }
    sessionStorageWrapper.setItem(MARKETING_EVENT_SESSION_KEY, frontend_events);
  }
}
