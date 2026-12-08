import {render, waitFor} from 'sentry-test/reactTestingLibrary';

import {useStripNotificationTrackingParams} from './notificationTracking';

function LandingPage() {
  useStripNotificationTrackingParams();
  return null;
}

describe('useStripNotificationTrackingParams', () => {
  it('removes notification tracking params from the URL', async () => {
    const {router} = render(<LandingPage />, {
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/issues/1/',
          query: {
            referrer: 'issue-slack',
            notification_uuid: 'notification-uuid',
            alert_type: 'issue',
          },
        },
      },
    });

    await waitFor(() => {
      expect(router.location.query).toEqual({alert_type: 'issue'});
    });
    expect(router.location.pathname).toBe('/organizations/org-slug/issues/1/');
  });

  it('keeps a referrer that does not come from a notification', () => {
    const {router} = render(<LandingPage />, {
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/issues/1/',
          query: {referrer: 'next-event'},
        },
      },
    });

    expect(router.location.query).toEqual({referrer: 'next-event'});
  });
});
