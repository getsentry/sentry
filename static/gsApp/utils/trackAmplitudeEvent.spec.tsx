import * as Amplitude from '@amplitude/analytics-browser';
import {ConfigFixture} from 'sentry-fixture/config';
import {UserFixture} from 'sentry-fixture/user';

import {ConfigStore} from 'sentry/stores/configStore';
import type {User} from 'sentry/types/user';

import {trackAmplitudeEvent} from 'getsentry/utils/trackAmplitudeEvent';

jest.unmock('getsentry/utils/trackAmplitudeEvent');

describe('trackAmplitudeEvent', () => {
  const user = UserFixture({});
  const data = {foo: 'bar'};
  const eventName = 'My Event';
  const orgId = 123;
  beforeEach(() => {
    ConfigStore.loadInitialData(
      ConfigFixture({enableAnalytics: true, user, 'getsentry.amplitudeApiKey': 'key'})
    );
  });
  afterEach(() => {
    jest.mocked(Amplitude.setUserId).mockClear();
    jest.mocked(Amplitude.track).mockClear();
    jest.mocked(Amplitude.setGroup).mockClear();
  });

  it('organization id is a number calls track', () => {
    expect(trackAmplitudeEvent(eventName, orgId, data)).toEqual({status: 'sent'});
    expect(Amplitude.setUserId).toHaveBeenCalledWith(user.id);
    expect(Amplitude.track).toHaveBeenCalledWith(eventName, data, undefined);
    expect(Amplitude.setGroup).toHaveBeenCalledWith('organization_id', orgId.toString());
  });
  it('two track calls only call setGroup once', () => {
    trackAmplitudeEvent(eventName, 454, data);
    trackAmplitudeEvent(eventName, 454, data);
    expect(Amplitude.track).toHaveBeenCalledTimes(2);
    expect(Amplitude.setGroup).toHaveBeenCalledTimes(1);
  });
  it('organization id is null calls track', () => {
    trackAmplitudeEvent(eventName, null, data);
    expect(Amplitude.track).toHaveBeenCalledWith(eventName, data, undefined);
    expect(Amplitude.setGroup).toHaveBeenCalledWith('organization_id', '');
  });
  it('organization id is undefined does not call track', () => {
    expect(trackAmplitudeEvent(eventName, undefined, data)).toEqual({
      status: 'skipped',
      reason: 'no organization_id',
    });
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
  it('does not track for an anonymous user', () => {
    ConfigStore.set('user', null as unknown as User);
    expect(trackAmplitudeEvent(eventName, null, data)).toEqual({
      status: 'skipped',
      reason: 'no user',
    });
    expect(Amplitude.setUserId).not.toHaveBeenCalled();
    expect(Amplitude.setGroup).not.toHaveBeenCalled();
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
  it('does not track before Amplitude has a key', () => {
    ConfigStore.set('getsentry.amplitudeApiKey', undefined);
    expect(trackAmplitudeEvent(eventName, orgId, data)).toEqual({
      status: 'skipped',
      reason: 'not loaded',
    });
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
  it('enableAnalytics is false', () => {
    ConfigStore.set('enableAnalytics', false);
    trackAmplitudeEvent(eventName, orgId, data);
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
});
