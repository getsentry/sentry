import {OrganizationFixture} from 'sentry-fixture/organization';

import {registerOverride} from 'sentry/overrideRegistry';
import {localStorageWrapper} from 'sentry/utils/localStorage';

import {makeAnalyticsFunction} from './makeAnalyticsFunction';

type Events = {'issue.viewed': {count: number}};

const trackEvent = makeAnalyticsFunction<Events>({'issue.viewed': 'Issue Viewed'});

describe('makeAnalyticsFunction', () => {
  const organization = OrganizationFixture({id: '3'});
  let log: jest.SpyInstance;

  beforeEach(() => {
    log = jest.spyOn(console, 'log').mockImplementation(() => {});
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '1');
  });

  afterEach(() => {
    localStorageWrapper.removeItem('DEBUG_ANALYTICS');
    jest.restoreAllMocks();
  });

  it('logs one debug entry when no analytics destinations are registered', () => {
    trackEvent('issue.viewed', {organization, count: 3});

    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.stringContaining('analytics'),
      expect.any(String),
      expect.any(String),
      'issue.viewed "Issue Viewed"',
      expect.any(String),
      'not sent (no analytics destinations)',
      {organization_id: '3', count: 3}
    );
  });

  it('logs nothing while Analytics Debug Mode is off', () => {
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '0');

    trackEvent('issue.viewed', {organization, count: 3});

    expect(log).not.toHaveBeenCalled();
  });

  // Registering is permanent for this module registry, so this test runs last.
  it('leaves logging to the registered destinations', () => {
    const rawTrackEvent = jest.fn();
    registerOverride('analytics:raw-track-event', rawTrackEvent);

    trackEvent('issue.viewed', {organization, count: 3});

    expect(rawTrackEvent).toHaveBeenCalledWith(
      {eventKey: 'issue.viewed', eventName: 'Issue Viewed', organization, count: 3},
      undefined
    );
    expect(log).not.toHaveBeenCalled();
  });
});
