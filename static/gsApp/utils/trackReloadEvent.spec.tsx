import {ConfigStore} from 'sentry/stores/configStore';

import {trackReloadEvent} from 'getsentry/utils/trackReloadEvent';

jest.unmock('getsentry/utils/trackReloadEvent');

describe('trackReloadEvent', () => {
  const eventName = 'my_event';
  const data = {foo: 'bar'};
  beforeEach(() => {
    ConfigStore.set('enableAnalytics', true);
    window.ra = {event: jest.fn()};
  });
  afterEach(() => {
    window.ra.event.mockClear();
  });

  it('calls window.ra.event with data', () => {
    expect(trackReloadEvent(eventName, data)).toEqual({status: 'sent'});
    expect(window.ra.event).toHaveBeenCalledWith(eventName, data);
  });
  it('enableAnalytics is false', () => {
    ConfigStore.set('enableAnalytics', false);
    expect(trackReloadEvent(eventName, data)).toEqual({
      status: 'skipped',
      reason: 'analytics disabled',
    });
    expect(window.ra.event).not.toHaveBeenCalled();
  });
});
