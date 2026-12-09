import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {setWindowLocation} from 'sentry-test/utils';

import {CUSTOM_REFERRER_KEY} from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import type {User} from 'sentry/types/user';
import {uniqueId} from 'sentry/utils/guid';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';

import {rawTrackAnalyticsEvent} from 'getsentry/utils/rawTrackAnalyticsEvent';
import {trackAmplitudeEvent} from 'getsentry/utils/trackAmplitudeEvent';
import {trackMarketingEvent} from 'getsentry/utils/trackMarketingEvent';
import {trackReloadEvent} from 'getsentry/utils/trackReloadEvent';

jest.mock('sentry/utils/guid');
jest.mock('getsentry/utils/trackAmplitudeEvent');
jest.mock('getsentry/utils/trackReloadEvent');
jest.mock('getsentry/utils/trackMarketingEvent');

describe('rawTrackAnalyticsEvent', () => {
  const user = ConfigStore.get('user');
  const organization = OrganizationFixture({orgRole: 'owner'});
  const subscription = SubscriptionFixture({organization, plan: 'am1_f'});
  const org_id = Number(organization.id);

  beforeEach(() => {
    jest.mocked(uniqueId).mockReturnValue('345');
  });

  afterEach(() => {
    ConfigStore.set('user', user);
    jest.mocked(trackReloadEvent).mockClear();
    jest.mocked(trackAmplitudeEvent).mockClear();
    jest.mocked(trackMarketingEvent).mockClear();
    jest.mocked(uniqueId).mockClear();
  });

  it('tracks in reload but not amplitude with undefined organization', () => {
    rawTrackAnalyticsEvent({
      // @ts-expect-error: We're explicitly testing a case with organization=undefined
      organization: undefined,
      eventKey: 'test_event',
      eventName: 'Test Event',
      someProp: 'value',
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({
        someProp: 'value',
        org_id: undefined,
        user_id: parseInt(user.id, 10),
      })
    );
    expect(trackAmplitudeEvent).not.toHaveBeenCalled();
  });

  it('does not track in Reload without an event key', () => {
    rawTrackAnalyticsEvent({
      eventName: null,
      eventKey: undefined,
      organization,
      someProp: 'value',
    });

    expect(trackReloadEvent).not.toHaveBeenCalled();
  });

  it('does not consume the custom referrer without an event', () => {
    sessionStorageWrapper.setItem(CUSTOM_REFERRER_KEY, JSON.stringify('batman'));

    rawTrackAnalyticsEvent({eventName: null, eventKey: undefined, organization});

    expect(sessionStorageWrapper.getItem(CUSTOM_REFERRER_KEY)).toBe(
      JSON.stringify('batman')
    );
    expect(trackReloadEvent).not.toHaveBeenCalled();
    expect(trackAmplitudeEvent).not.toHaveBeenCalled();

    sessionStorageWrapper.removeItem(CUSTOM_REFERRER_KEY);
  });

  it('tracks named events without a Reload event key', () => {
    rawTrackAnalyticsEvent({
      eventName: 'Test Event',
      eventKey: undefined,
      organization,
      someProp: 'value',
    });

    expect(trackReloadEvent).not.toHaveBeenCalled();
    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({someProp: 'value'}),
      {time: undefined}
    );
  });

  it('coerces organization_id and project_id and honor existing analytics sessions', () => {
    sessionStorageWrapper.setItem('ANALYTICS_SESSION', '789');
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization,
      someProp: 'value',
      project_id: '456',
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({
        someProp: 'value',
        project_id: 456,
        org_id,
        user_id: parseInt(user.id, 10),
        role: 'owner',
        analytics_session_id: '789',
      })
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({
        someProp: 'value',
        role: 'owner',
        project_id: 456,
        analytics_session_id: '789',
        url: 'http://localhost/',
      }),
      {time: undefined}
    );
    expect(uniqueId).not.toHaveBeenCalled();
    sessionStorageWrapper.removeItem('ANALYTICS_SESSION');
    expect(trackMarketingEvent).not.toHaveBeenCalled();
  });

  it('allows null organization and set analytics session if missing', () => {
    sessionStorageWrapper.removeItem('ANALYTICS_SESSION');
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization: null,
      someProp: 'value',
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({
        someProp: 'value',
        org_id: null,
        analytics_session_id: '345',
      })
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      null,
      expect.objectContaining({someProp: 'value', analytics_session_id: '345'}),
      {time: undefined}
    );
    expect(uniqueId).toHaveBeenCalledWith();
  });

  it('allows string for organization', () => {
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization: org_id.toString(),
      someProp: 'value',
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({someProp: 'value', org_id})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({someProp: 'value'}),
      {time: undefined}
    );
  });

  it('if organization is a non number string then use undefined as value', () => {
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization: 'lol',
      someProp: 'value',
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({someProp: 'value', org_id: undefined})
    );

    expect(trackAmplitudeEvent).not.toHaveBeenCalled();
  });

  it('pass custom referrer', () => {
    setWindowLocation('http:/localhost/?referrer=test');
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization,
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({custom_referrer: 'test'})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({custom_referrer: 'test'}),
      {time: undefined}
    );
    setWindowLocation('http:/localhost/');
  });

  it('sets custom_referrer if found in local storage', () => {
    sessionStorageWrapper.setItem(CUSTOM_REFERRER_KEY, JSON.stringify('batman'));
    setWindowLocation('http:/localhost');
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization,
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({custom_referrer: 'batman'})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({custom_referrer: 'batman'}),
      {time: undefined}
    );
    setWindowLocation('http:/localhost/');
    expect(sessionStorageWrapper.getItem(CUSTOM_REFERRER_KEY)).toBeNull();
  });

  it('start analytics session', () => {
    rawTrackAnalyticsEvent(
      {eventKey: 'test_event', eventName: 'Test Event', organization: null},
      {startSession: true}
    );

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({analytics_session_id: '345'})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      null,
      expect.objectContaining({analytics_session_id: '345'}),
      {time: undefined}
    );
    expect(uniqueId).toHaveBeenCalledWith();
  });

  it('tracks logged-out events in Amplitude but not Reload', () => {
    ConfigStore.set('user', null as unknown as User);

    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization: null,
      someProp: 'value',
    });

    expect(trackReloadEvent).not.toHaveBeenCalled();
    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      null,
      expect.objectContaining({someProp: 'value', user_age: null}),
      {time: undefined}
    );
  });

  it('accepts subscription and sets plan', () => {
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization,
      subscription,
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({plan: 'am1_f'})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({plan: 'am1_f'}),
      {time: undefined}
    );
  });
  it('applys mapValuesFn', () => {
    rawTrackAnalyticsEvent(
      {eventKey: 'test_event', eventName: 'Test Event', organization},
      {mapValuesFn: data => ({...data, new_field: 'test'})}
    );

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({new_field: 'test'})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({new_field: 'test'}),
      {time: undefined}
    );
  });

  it('send to marketing', () => {
    rawTrackAnalyticsEvent({
      eventKey: 'growth.onboarding_clicked_need_help',
      eventName: 'Growth: Onboarding Clicked Need Help',
      organization,
      subscription,
    });

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'growth.onboarding_clicked_need_help',
      expect.objectContaining({plan: 'am1_f'})
    );

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Growth: Onboarding Clicked Need Help',
      org_id,
      expect.objectContaining({plan: 'am1_f'}),
      {time: undefined}
    );

    expect(trackMarketingEvent).toHaveBeenCalledWith(
      'Growth: Onboarding Clicked Need Help'
    );
  });
  it('sets previous_referrer', () => {
    sessionStorageWrapper.setItem('previous_referrer', 'something');
    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: 'Test Event',
      organization,
    });

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({previous_referrer: 'something'}),
      {time: undefined}
    );
    sessionStorageWrapper.removeItem('previous_referrer');
  });
  it('pass in timestamp', () => {
    rawTrackAnalyticsEvent(
      {
        eventKey: 'test_event',
        eventName: 'Test Event',
        organization: org_id.toString(),
        someProp: 'value',
      },
      {time: 123}
    );
    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({someProp: 'value'}),
      {time: 123}
    );
    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({
        someProp: 'value',
        org_id,
        user_id: parseInt(user.id, 10),
        sent_at: '123',
      })
    );
  });

  it('sends Reload right away and Amplitude once a pending event name resolves', async () => {
    let resolveName!: (name: string | null) => void;
    const pendingEventName = new Promise<string | null>(resolve => {
      resolveName = resolve;
    });
    setWindowLocation('https://sentry.io/issues/1/');

    rawTrackAnalyticsEvent(
      {eventKey: 'test_event', eventName: null, pendingEventName, organization},
      {time: 123}
    );

    expect(trackReloadEvent).toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({org_id, sent_at: '123'})
    );
    expect(trackReloadEvent).not.toHaveBeenCalledWith(
      'test_event',
      expect.objectContaining({pendingEventName})
    );
    expect(trackAmplitudeEvent).not.toHaveBeenCalled();

    // The page moves on before the name arrives
    setWindowLocation('https://sentry.io/issues/2/');
    resolveName('Test Event');
    await pendingEventName;
    await Promise.resolve();

    expect(trackAmplitudeEvent).toHaveBeenCalledWith(
      'Test Event',
      org_id,
      expect.objectContaining({url: 'https://sentry.io/issues/1/'}),
      {time: 123}
    );
  });

  it('skips Amplitude when a pending event name resolves to null', async () => {
    const pendingEventName = Promise.resolve(null);

    rawTrackAnalyticsEvent({
      eventKey: 'test_event',
      eventName: null,
      pendingEventName,
      organization,
    });
    await pendingEventName;
    await Promise.resolve();

    expect(trackReloadEvent).toHaveBeenCalledTimes(1);
    expect(trackAmplitudeEvent).not.toHaveBeenCalled();
  });

  it('stops holding events for Amplitude once too many wait for a name', async () => {
    let resolveName!: (name: string | null) => void;
    const pendingEventName = new Promise<string | null>(resolve => {
      resolveName = resolve;
    });

    for (let i = 0; i < 150; i++) {
      rawTrackAnalyticsEvent({
        eventKey: 'test_event',
        eventName: null,
        pendingEventName,
        organization,
      });
    }
    expect(trackReloadEvent).toHaveBeenCalledTimes(150);

    resolveName('Test Event');
    await pendingEventName;
    await Promise.resolve();

    expect(trackAmplitudeEvent).toHaveBeenCalledTimes(100);
  });
});
