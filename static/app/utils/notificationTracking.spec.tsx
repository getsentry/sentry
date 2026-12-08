import {stripNotificationTrackingParams} from './notificationTracking';

describe('stripNotificationTrackingParams', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/');
  });

  it('removes notification tracking params from the URL', () => {
    window.history.replaceState(
      null,
      '',
      '/organizations/org-slug/issues/1/?referrer=issue-slack&notification_uuid=notification-uuid&alert_type=issue#activity'
    );

    stripNotificationTrackingParams();

    expect(window.location.pathname).toBe('/organizations/org-slug/issues/1/');
    expect(window.location.search).toBe('?alert_type=issue');
    expect(window.location.hash).toBe('#activity');
  });

  it('keeps a referrer that does not come from a notification', () => {
    window.history.replaceState(
      null,
      '',
      '/organizations/org-slug/issues/1/?referrer=next-event'
    );

    stripNotificationTrackingParams();

    expect(window.location.search).toBe('?referrer=next-event');
  });
});
