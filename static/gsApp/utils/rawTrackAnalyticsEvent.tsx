import {createLoader} from 'nuqs';

import {CUSTOM_REFERRER_KEY} from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import type {Overrides} from 'sentry/types/overrides';
import type {User} from 'sentry/types/user';
import {getDaysSinceDate} from 'sentry/utils/getDaysSinceDate';
import {uniqueId} from 'sentry/utils/guid';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';
import {parseAsSingleScalar} from 'sentry/utils/url/parseAsSingleScalar';
import {readStorageValue} from 'sentry/utils/useSessionStorage';

import type {Subscription} from 'getsentry/types';
import {isTrial} from 'getsentry/utils/subscriptionChecks';

import {trackAmplitudeEvent} from './trackAmplitudeEvent';
import {trackMarketingEvent} from './trackMarketingEvent';
import {trackPendoEvent} from './trackPendoEvent';
import {trackReloadEvent} from './trackReloadEvent';

/**
 * Fields that are listed here which are passed to trackAnalyticsEvent's data
 * will automatically be coerced into integers.
 */
const COERCE_FIELDS = ['project_id', 'organization_id', 'user_id', 'org_id'];

function coerceNumber(value: string | undefined | null) {
  const originalValue = value;

  if (value === undefined) {
    return;
  }

  if (value === null) {
    return null;
  }

  // Attempt to coerce the value to a number
  const numberValue = Number(value);

  // Still unable to coerce to a number? that's a failure
  if (isNaN(numberValue)) {
    throw new Error(`Unable to coerce value to number: '${originalValue}'`);
  }

  return numberValue;
}

const MARKETING_EVENT_NAMES = new Set([
  'Growth: Onboarding Load Choose Platform Page',
  'Growth: Onboarding Choose Platform',
  'Growth: Onboarding Start Onboarding',
  'Growth: Onboarding View Sample Event',
  'Growth: Onboarding Click Set Up Your Project',
  'Growth: Onboarding Take to Error',
  'Growth: Onboarding Clicked Need Help',
]);

const ANALYTICS_SESSION = 'ANALYTICS_SESSION';

const startAnalyticsSession = () => {
  const sessionId = uniqueId();
  sessionStorageWrapper.setItem(ANALYTICS_SESSION, sessionId);
  return sessionId;
};

const getAnalyticsSessionId = () => sessionStorageWrapper.getItem(ANALYTICS_SESSION);

const hasAnalyticsDebug = () => localStorageWrapper.getItem('DEBUG_ANALYTICS') === '1';

const getCustomReferrer = () => {
  const {referrer} = createLoader({referrer: parseAsSingleScalar})(
    window.location.search
  );
  const storedReferrer = readStorageValue(CUSTOM_REFERRER_KEY, null) as string | null;
  // ?referrer takes precedence, but still unset session stored referrer.
  if (storedReferrer) {
    sessionStorageWrapper.removeItem(CUSTOM_REFERRER_KEY);
  }
  if (referrer) {
    return referrer;
  }
  return storedReferrer;
};

const getOrganizationId = (
  organization: Organization | string | null
): number | undefined | null => {
  // this should never happen, but untyped callers may still pass an undefined org
  if (organization === undefined) {
    // eslint-disable-next-line no-console
    console.warn('Unexpected undefined organization');
    return undefined;
  }
  if (typeof organization === 'string') {
    const orgId = Number(organization);
    if (isNaN(orgId)) {
      // eslint-disable-next-line no-console
      console.warn(`Invalid organization ID: ${organization}`);
      return undefined;
    }
    return orgId;
  }
  // if organization is null, organization_id needs to be null
  return organization === null ? null : Number(organization.id);
};

const getOrganizationAge = (
  organization: Organization | string | null
): number | null => {
  if (typeof organization === 'string') {
    return null;
  }
  if (typeof organization?.dateCreated === 'string') {
    const orgAge = getDaysSinceDate(organization?.dateCreated);
    return orgAge;
  }
  return null;
};

const getUserAge = (user: User | null): number | null => {
  if (!user) {
    return null;
  }

  return getDaysSinceDate(user.dateJoined);
};
type RawTrackEventHook = Overrides['analytics:raw-track-event'];
type Params = Parameters<RawTrackEventHook>[0] & {
  /**
   * Resolves to the Amplitude event name when `eventName` is not known yet.
   * Reload only needs the event key, so it is sent without waiting for this.
   */
  pendingEventName?: Promise<string | null>;
  subscription?: Subscription;
};

type Options = Parameters<RawTrackEventHook>[1];

/**
 * Returns true if the organization input has all the properties of a full organization
 */
function isFullOrganization(
  organization: Params['organization']
): organization is Organization {
  return !!organization && typeof organization !== 'string';
}

/**
 * How many events may wait for their Amplitude name at once. The names load on
 * the first interaction, a page left alone must not collect events forever.
 */
const MAX_EVENTS_WAITING_FOR_NAME = 100;
let eventsWaitingForName = 0;

export function rawTrackAnalyticsEvent(
  {eventKey, eventName, pendingEventName, organization, subscription, ...data}: Params,
  options?: Options
) {
  if (!eventKey && !eventName && !pendingEventName) {
    return;
  }
  try {
    // apply custom function map parameters
    const {mapValuesFn} = options || {};
    if (mapValuesFn) {
      data = mapValuesFn(data);
    }
    const time = options?.time;

    const organization_id = getOrganizationId(organization);

    // Coerce number fields
    Object.keys(data)
      .filter(field => COERCE_FIELDS.includes(field))
      .forEach(field => (data[field] = coerceNumber(data[field])));

    let sessionId = options?.startSession
      ? startAnalyticsSession()
      : getAnalyticsSessionId();
    // we should always have a session id but if we don't, we should generate one
    if (!sessionId) {
      sessionId = startAnalyticsSession();
    }
    data.analytics_session_id = sessionId;

    // add custom referrer if available
    const customReferrer = getCustomReferrer();
    if (customReferrer) {
      data.custom_referrer = customReferrer;
    }

    // add in previous referrer if different than custom referrer
    const prevReferrer = sessionStorageWrapper.getItem('previous_referrer');
    if (prevReferrer && prevReferrer !== customReferrer) {
      data.previous_referrer = prevReferrer;
    }

    // pass in properties if we have the full organization
    if (isFullOrganization(organization)) {
      data.role = organization.orgRole;
    }

    // add in plan information
    if (subscription) {
      data.plan = data.plan || subscription.plan;
      if (data.can_trial === undefined) {
        data.can_trial = subscription.canTrial;
      }
      if (data.is_trial === undefined) {
        data.is_trial = isTrial(subscription);
      }
      // we can add more fields but we should be carefull about which ones to add
      // since Amplitude is an external vendor
    }

    // debug mode will console.log the event parameters
    if (hasAnalyticsDebug()) {
      // eslint-disable-next-line no-console
      console.log('rawTrackAnalyticsEvent', {eventKey, eventName, ...data});
    }

    // Prepare reloads data payload. If the organization_id is passed we include
    // that in the data payload.
    const user = ConfigStore.get('user');
    const userId = coerceNumber(user?.id);
    const reloadOrganizationId = data.organization_id ?? organization_id;

    if (eventKey && (userId || reloadOrganizationId)) {
      const reloadData = {
        user_id: userId,
        org_id: organization_id,
        organization_id: reloadOrganizationId,
        allow_no_schema: true,
        sent_at: (time || Date.now()).toString(),
        ...data,
      };
      trackReloadEvent(eventKey, reloadData);
    }
    if (!eventName && !pendingEventName) {
      return;
    }

    // Everything the named destinations get is read here, at call time. The
    // name itself may only arrive after the page has moved on.
    const orgAge = getOrganizationAge(organization);
    const userAge = getUserAge(user);
    // add in url for amplitude events as reload has it automatically added
    const dataWithUrl = {
      url: window.location.href,
      user_age: userAge,
      organization_age: orgAge,
      ...data,
    };
    const sendNamedEvent = (name: string, namedOptions: {time?: number}) => {
      if (organization_id !== undefined) {
        trackAmplitudeEvent(name, organization_id, dataWithUrl, namedOptions);
        trackPendoEvent(name, data);
      }
      // using the eventName for marketing event names
      if (MARKETING_EVENT_NAMES.has(name)) {
        trackMarketingEvent(name);
      }
    };

    if (eventName) {
      sendNamedEvent(eventName, {time});
      return;
    }
    if (!pendingEventName || eventsWaitingForName >= MAX_EVENTS_WAITING_FOR_NAME) {
      return;
    }

    const calledAt = time ?? Date.now();
    eventsWaitingForName++;
    pendingEventName
      .then(name => {
        eventsWaitingForName--;
        if (name) {
          sendNamedEvent(name, {time: calledAt});
        }
      })
      .catch(err => {
        // eslint-disable-next-line no-console
        console.error('Error tracking analytics event', err);
      });
  } catch (err) {
    // eslint-disable-next-line no-console
    console.error('Error tracking analytics event', err);
  }
}
