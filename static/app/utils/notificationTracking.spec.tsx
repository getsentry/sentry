import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  useNotificationUuid,
  useStripNotificationTrackingParams,
} from './notificationTracking';

function LandingPage() {
  useStripNotificationTrackingParams();
  const notificationUuid = useNotificationUuid();
  return <div>notification: {notificationUuid ?? 'none'}</div>;
}

describe('useStripNotificationTrackingParams', () => {
  it('moves the notification UUID from the URL into history state', async () => {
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
    expect(router.location.state).toEqual({notificationUuid: 'notification-uuid'});
    expect(screen.getByText('notification: notification-uuid')).toBeInTheDocument();
  });

  it('keeps a referrer that does not come from a notification', async () => {
    const {router} = render(<LandingPage />, {
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/issues/1/',
          query: {referrer: 'next-event'},
        },
      },
    });

    expect(await screen.findByText('notification: none')).toBeInTheDocument();
    expect(router.location.query).toEqual({referrer: 'next-event'});
  });
});
