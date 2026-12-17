import {ConfigStore} from 'sentry/stores/configStore';

import {
  sendMarketingEvent,
  trackMarketingEvent,
} from 'getsentry/utils/trackMarketingEvent';

jest.unmock('getsentry/utils/trackMarketingEvent');

describe('trackMarketingEvent', () => {
  const eventName = 'my_event';
  beforeEach(() => {
    ConfigStore.set('enableAnalytics', true);
    window.ga = jest.fn();
  });
  afterEach(() => {
    window.ga.mockClear();
  });

  it('calls window.ga with event_label', () => {
    const data = {event_label: 'my_label'};
    trackMarketingEvent(eventName, data);
    expect(window.ga).toHaveBeenCalledWith('send', {
      hitType: 'event',
      eventCategory: 'User',
      eventAction: eventName,
      eventLabel: 'my_label',
    });
  });
  it('calls window.ga without event_label', () => {
    trackMarketingEvent(eventName);
    expect(window.ga).toHaveBeenCalledWith('send', {
      hitType: 'event',
      eventCategory: 'User',
      eventAction: eventName,
      eventLabel: undefined,
    });
  });
  it('enableAnalytics is false', () => {
    ConfigStore.set('enableAnalytics', false);
    expect(sendMarketingEvent(eventName)).toEqual({
      status: 'skipped',
      reason: 'analytics disabled',
    });
    expect(window.ga).not.toHaveBeenCalled();
  });
});
