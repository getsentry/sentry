import {OrganizationFixture} from 'sentry-fixture/organization';

import {ConfigStore} from 'sentry/stores/configStore';
import {localStorageWrapper} from 'sentry/utils/localStorage';

import {rawTrackAnalyticsEvent} from 'getsentry/utils/rawTrackAnalyticsEvent';
import {trackMarketingEvent} from 'getsentry/utils/trackMarketingEvent';

jest.unmock('getsentry/utils/trackAmplitudeEvent');
jest.unmock('getsentry/utils/trackReloadEvent');
jest.unmock('getsentry/utils/trackMarketingEvent');

describe('Analytics Debug Mode', () => {
  const organization = OrganizationFixture();
  const user = ConfigStore.get('user');
  let log: jest.SpyInstance;

  beforeEach(() => {
    log = jest.spyOn(console, 'log').mockImplementation(() => {});
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '1');
    ConfigStore.set('enableAnalytics', true);
    ConfigStore.set('getsentry.amplitudeApiKey', 'key');
    window.ra = {event: jest.fn()};
    window.ga = jest.fn();
  });

  afterEach(() => {
    localStorageWrapper.removeItem('DEBUG_ANALYTICS');
    jest.restoreAllMocks();
  });

  it('logs one entry per event with every destination and all properties', () => {
    rawTrackAnalyticsEvent({
      eventKey: 'issue.viewed',
      eventName: 'Issue Viewed',
      organization,
      count: 3,
    });

    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.stringContaining('analytics'),
      expect.any(String),
      expect.any(String),
      'issue.viewed "Issue Viewed"',
      expect.any(String),
      'Reload: sent, Amplitude: sent, Pendo: skipped (not loaded)',
      expect.objectContaining({
        // Reload only
        user_id: Number(user.id),
        org_id: Number(organization.id),
        allow_no_schema: true,
        sent_at: expect.any(String),
        // Amplitude only
        url: expect.any(String),
        user_age: expect.any(Number),
        organization_age: expect.any(Number),
        // event params
        count: 3,
      })
    );
  });

  it('reports every destination as sent when their scripts are loaded', () => {
    // sentry.io loads Reload and Pendo from the Django template and has an Amplitude key.
    window.pendo = {track: jest.fn()};

    rawTrackAnalyticsEvent({
      eventKey: 'issue.viewed',
      eventName: 'Issue Viewed',
      organization,
    });

    expect(window.ra.event).toHaveBeenCalledTimes(1);
    expect(window.pendo.track).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      expect.any(String),
      'issue.viewed "Issue Viewed"',
      expect.any(String),
      'Reload: sent, Amplitude: sent, Pendo: sent',
      expect.any(Object)
    );
    window.pendo = undefined;
  });

  it('logs why each destination skipped the event', () => {
    ConfigStore.set('enableAnalytics', false);

    rawTrackAnalyticsEvent({
      eventKey: undefined,
      eventName: 'Issue Viewed',
      organization: null,
    });

    expect(window.ra.event).not.toHaveBeenCalled();
    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      expect.any(String),
      '"Issue Viewed"',
      expect.any(String),
      'Reload: skipped (no eventKey), Amplitude: skipped (analytics disabled), Pendo: skipped (not loaded)',
      expect.any(Object)
    );
  });

  it('reports destinations whose scripts are not loaded as skipped', () => {
    // Deploy previews and dev-ui get no Amplitude key and no Reload or GA scripts.
    ConfigStore.set('getsentry.amplitudeApiKey', undefined);
    window.ra = undefined;
    window.ga = undefined;

    rawTrackAnalyticsEvent({
      eventKey: 'growth.onboarding_clicked_need_help',
      eventName: 'Growth: Onboarding Clicked Need Help',
      organization,
    });

    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      expect.any(String),
      expect.any(String),
      expect.any(String),
      'Reload: skipped (not loaded), Amplitude: skipped (not loaded), Pendo: skipped (not loaded), Google: skipped (not loaded)',
      expect.any(Object)
    );
  });

  it('includes Google in the one entry for marketing events', () => {
    rawTrackAnalyticsEvent({
      eventKey: 'growth.onboarding_clicked_need_help',
      eventName: 'Growth: Onboarding Clicked Need Help',
      organization,
    });

    expect(window.ga).toHaveBeenCalled();
    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      expect.any(String),
      expect.any(String),
      expect.any(String),
      'Reload: sent, Amplitude: sent, Pendo: skipped (not loaded), Google: sent',
      expect.any(Object)
    );
  });

  it('logs marketing events sent directly to Google', () => {
    trackMarketingEvent('Start Trial');

    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      expect.any(String),
      '"Start Trial"',
      expect.any(String),
      'Google: sent',
      {event_category: 'User', event_label: undefined}
    );
  });

  it('logs nothing while the mode is off', () => {
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '0');

    rawTrackAnalyticsEvent({
      eventKey: 'issue.viewed',
      eventName: 'Issue Viewed',
      organization,
    });

    expect(window.ra.event).toHaveBeenCalled();
    expect(log).not.toHaveBeenCalled();
  });
});
