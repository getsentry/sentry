import {act} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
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
    act(() => setAnalyticsXRayEnabled(true));
  });

  afterEach(() => {
    act(() => setAnalyticsXRayEnabled(false));
  });

  it('shows the overlay to a Sentry employee in a flagged org', async () => {
    setUserEmail('employee@sentry.io');
    render(
      <AnalyticsXRayOverlayProvider>
        <div>app</div>
      </AnalyticsXRayOverlayProvider>,
      {organization: OrganizationFixture({features: ['analytics-xray']})}
    );

    expect(
      await screen.findByRole('region', {name: 'Analytics XRay'})
    ).toBeInTheDocument();
    expect(isAnalyticsXRayCapturing()).toBe(true);
  });

  it('ignores a stored "on" value when the org loses the flag', () => {
    setUserEmail('employee@sentry.io');
    render(
      <AnalyticsXRayOverlayProvider>
        <div>app</div>
      </AnalyticsXRayOverlayProvider>,
      {organization: OrganizationFixture({features: []})}
    );

    expect(screen.getByText('app')).toBeInTheDocument();
    expect(
      screen.queryByRole('region', {name: 'Analytics XRay'})
    ).not.toBeInTheDocument();
    expect(isAnalyticsXRayCapturing()).toBe(false);
  });

  it('hides the overlay from users who are not Sentry employees', () => {
    setUserEmail('someone@example.com');
    render(
      <AnalyticsXRayOverlayProvider>
        <div>app</div>
      </AnalyticsXRayOverlayProvider>,
      {organization: OrganizationFixture({features: ['analytics-xray']})}
    );

    expect(
      screen.queryByRole('region', {name: 'Analytics XRay'})
    ).not.toBeInTheDocument();
    expect(isAnalyticsXRayCapturing()).toBe(false);
  });
});
