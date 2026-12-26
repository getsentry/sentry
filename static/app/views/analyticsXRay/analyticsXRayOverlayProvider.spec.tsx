import {act} from 'react';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {
  isAnalyticsXRayCapturing,
  setAnalyticsXRayEnabled,
} from 'sentry/utils/analytics/analyticsXRay';

import {AnalyticsXRayOverlayProvider} from './analyticsXRayOverlayProvider';

function setUserEmail(email: string) {
  ConfigStore.set('user', UserFixture({emails: [{id: '1', email, is_verified: true}]}));
}

describe('AnalyticsXRayOverlayProvider', () => {
  beforeEach(() => {
    act(() => setAnalyticsXRayEnabled('areas', true));
  });

  afterEach(() => {
    act(() => setAnalyticsXRayEnabled('areas', false));
  });

  it('shows the overlay to a Sentry employee', async () => {
    setUserEmail('employee@sentry.io');
    render(
      <AnalyticsXRayOverlayProvider>
        <div>app</div>
      </AnalyticsXRayOverlayProvider>
    );

    expect(await screen.findByTestId('analytics-xray-overlay')).toBeInTheDocument();
    expect(isAnalyticsXRayCapturing()).toBe(true);
  });

  it('hides the overlay from users who are not Sentry employees', () => {
    setUserEmail('someone@example.com');
    render(
      <AnalyticsXRayOverlayProvider>
        <div>app</div>
      </AnalyticsXRayOverlayProvider>
    );

    expect(screen.queryByTestId('analytics-xray-overlay')).not.toBeInTheDocument();
    expect(isAnalyticsXRayCapturing()).toBe(false);
  });
});
