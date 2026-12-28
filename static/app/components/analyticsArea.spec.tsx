import {act} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import * as analytics from 'sentry/utils/analytics';
import {setAnalyticsXRayEnabled} from 'sentry/utils/analytics/analyticsXRay';

import {AnalyticsArea, useAnalyticsArea} from './analyticsArea';

function TestButton({org}: {org: Organization}) {
  const area = useAnalyticsArea();

  return (
    <button
      data-test-id="my-button"
      onClick={() => {
        analytics.trackAnalytics('button-clicked', {organization: org, area});
      }}
    />
  );
}

describe('AnalyticsAreaProvider', () => {
  const organization = OrganizationFixture();
  const analyticsSpy = jest.spyOn(analytics, 'trackAnalytics');

  it('Appends names when nested', async () => {
    render(
      <AnalyticsArea name="feedback">
        <AnalyticsArea name="details">
          <AnalyticsArea name="activity">
            <TestButton org={organization} />
          </AnalyticsArea>
        </AnalyticsArea>
      </AnalyticsArea>
    );

    const button = screen.getByTestId('my-button');
    await userEvent.click(button);

    expect(analyticsSpy).toHaveBeenCalledWith('button-clicked', {
      organization,
      area: 'feedback.details.activity',
    });
  });

  it('Overrides parent area when specified', async () => {
    render(
      <AnalyticsArea name="feedback">
        <AnalyticsArea name="details">
          <AnalyticsArea name="my-modal" overrideParent>
            <TestButton org={organization} />
          </AnalyticsArea>
        </AnalyticsArea>
      </AnalyticsArea>
    );

    const button = screen.getByTestId('my-button');
    await userEvent.click(button);

    expect(analyticsSpy).toHaveBeenCalledWith('button-clicked', {
      organization,
      area: 'my-modal',
    });
  });
});

describe('AnalyticsArea markers for Analytics XRay Mode', () => {
  beforeEach(() => {
    ConfigStore.set(
      'user',
      UserFixture({emails: [{id: '1', email: 'employee@sentry.io', is_verified: true}]})
    );
  });

  afterEach(() => {
    act(() => setAnalyticsXRayEnabled('areas', false));
  });

  it('renders no markers while the mode is off', () => {
    render(
      <AnalyticsArea name="feedback">
        <p>Feedback list</p>
      </AnalyticsArea>
    );

    expect(document.querySelector('template')).not.toBeInTheDocument();
  });

  it('renders start and end markers around its children while the mode is on', () => {
    act(() => setAnalyticsXRayEnabled('areas', true));
    render(
      <AnalyticsArea name="feedback">
        <AnalyticsArea name="details">
          <p>Feedback details</p>
        </AnalyticsArea>
      </AnalyticsArea>
    );

    const start = document.querySelector(
      '[data-analytics-area-start="feedback.details"]'
    );
    const id = start?.getAttribute('data-analytics-area-id');
    const end = document.querySelector(`[data-analytics-area-end="${id}"]`);
    expect(start?.nextElementSibling).toBe(screen.getByText('Feedback details'));
    expect(end?.previousElementSibling).toBe(screen.getByText('Feedback details'));
  });

  it('keeps its children mounted when the mode is toggled', async () => {
    render(
      <AnalyticsArea name="feedback">
        <input aria-label="Reply" />
      </AnalyticsArea>
    );
    const input = screen.getByRole('textbox', {name: 'Reply'});
    await userEvent.type(input, 'Thanks!');

    act(() => setAnalyticsXRayEnabled('areas', true));

    expect(screen.getByRole('textbox', {name: 'Reply'})).toBe(input);
    expect(input).toHaveValue('Thanks!');
  });
});
