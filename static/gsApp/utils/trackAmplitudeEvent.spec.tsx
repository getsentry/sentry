import * as Amplitude from '@amplitude/analytics-browser';
import {ConfigFixture} from 'sentry-fixture/config';
import {UserFixture} from 'sentry-fixture/user';

import {ConfigStore} from 'sentry/stores/configStore';
import type {User} from 'sentry/types/user';

import {withAmplitude} from 'getsentry/utils/amplitude';
import {trackAmplitudeEvent} from 'getsentry/utils/trackAmplitudeEvent';

jest.unmock('getsentry/utils/trackAmplitudeEvent');

// Amplitude loads on the first interaction, resolves once every queued call has run
const amplitudeCalls = () => {
  const calls = withAmplitude(() => {});
  window.dispatchEvent(new Event('pointerdown'));
  return calls;
};

describe('trackAmplitudeEvent', () => {
  const user = UserFixture({});
  const data = {foo: 'bar'};
  const eventName = 'My Event';
  const orgId = 123;
  beforeEach(() => {
    ConfigStore.loadInitialData(ConfigFixture({enableAnalytics: true, user}));
  });
  afterEach(() => {
    jest.mocked(Amplitude.setUserId).mockClear();
    jest.mocked(Amplitude.track).mockClear();
    jest.mocked(Amplitude.setGroup).mockClear();
  });

  it('organization id is a number calls track', async () => {
    trackAmplitudeEvent(eventName, orgId, data);
    await amplitudeCalls();
    expect(Amplitude.setUserId).toHaveBeenCalledWith(user.id);
    expect(Amplitude.track).toHaveBeenCalledWith(eventName, data, {
      time: expect.any(Number),
    });
    expect(Amplitude.setGroup).toHaveBeenCalledWith('organization_id', orgId.toString());
  });
  it('two track calls only call setGroup once', async () => {
    trackAmplitudeEvent(eventName, 454, data);
    trackAmplitudeEvent(eventName, 454, data);
    await amplitudeCalls();
    expect(Amplitude.track).toHaveBeenCalledTimes(2);
    expect(Amplitude.setGroup).toHaveBeenCalledTimes(1);
  });
  it('organization id is null calls track', async () => {
    trackAmplitudeEvent(eventName, null, data);
    await amplitudeCalls();
    expect(Amplitude.track).toHaveBeenCalledWith(eventName, data, {
      time: expect.any(Number),
    });
    expect(Amplitude.setGroup).toHaveBeenCalledWith('organization_id', '');
  });
  it('organization id is undefined does not call track', async () => {
    trackAmplitudeEvent(eventName, undefined, data);
    await amplitudeCalls();
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
  it('does not track for an anonymous user', async () => {
    ConfigStore.set('user', null as unknown as User);
    trackAmplitudeEvent(eventName, null, data);
    await amplitudeCalls();
    expect(Amplitude.setUserId).not.toHaveBeenCalled();
    expect(Amplitude.setGroup).not.toHaveBeenCalled();
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
  it('enableAnalytics is false', async () => {
    ConfigStore.set('enableAnalytics', false);
    trackAmplitudeEvent(eventName, orgId, data);
    await amplitudeCalls();
    expect(Amplitude.track).not.toHaveBeenCalled();
  });
});
