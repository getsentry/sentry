import {ConfigStore} from 'sentry/stores/configStore';
import {localStorageWrapper} from 'sentry/utils/localStorage';

import {trackMarketingEvent} from 'getsentry/utils/trackMarketingEvent';
import {trackReloadEvent} from 'getsentry/utils/trackReloadEvent';

jest.unmock('getsentry/utils/trackReloadEvent');
jest.unmock('getsentry/utils/trackMarketingEvent');

describe('Analytics Debug Mode', () => {
  let log: jest.SpyInstance;

  beforeEach(() => {
    log = jest.spyOn(console, 'log').mockImplementation(() => {});
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '1');
    ConfigStore.set('enableAnalytics', true);
    window.ra = {event: jest.fn()};
  });

  afterEach(() => {
    localStorageWrapper.removeItem('DEBUG_ANALYTICS');
    jest.restoreAllMocks();
  });

  it('logs the payload a destination sends', () => {
    trackReloadEvent('issue.viewed', {org_id: 1});

    expect(window.ra.event).toHaveBeenCalledWith('issue.viewed', {org_id: 1});
    expect(log).toHaveBeenCalledWith(
      expect.stringContaining('Reload:'),
      expect.any(String),
      '',
      'issue.viewed',
      {org_id: 1}
    );
  });

  it('logs a skipped send with its reason', () => {
    ConfigStore.set('enableAnalytics', false);

    trackReloadEvent('issue.viewed', {org_id: 1});

    expect(window.ra.event).not.toHaveBeenCalled();
    expect(log).toHaveBeenCalledWith(
      expect.stringContaining('Reload skipped (enableAnalytics is off)'),
      expect.any(String),
      '',
      'issue.viewed',
      {org_id: 1}
    );
  });

  it('logs marketing events sent directly to Google', () => {
    trackMarketingEvent('Start Trial');

    expect(log).toHaveBeenCalledWith(
      expect.stringContaining('Google:'),
      expect.any(String),
      '',
      'Start Trial',
      {event_category: 'User', event_label: undefined}
    );
  });

  it('logs nothing while the mode is off', () => {
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '0');

    trackReloadEvent('issue.viewed', {org_id: 1});

    expect(log).not.toHaveBeenCalled();
  });
});
