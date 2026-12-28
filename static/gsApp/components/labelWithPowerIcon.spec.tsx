import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {LabelWithPowerIcon} from 'getsentry/components/labelWithPowerIcon';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

describe('LabelWithPowerIcon', () => {
  const organization = OrganizationFixture({features: []});

  beforeEach(() => {
    SubscriptionStore.init();
    MockApiClient.clearMockResponses();
  });

  it('renders the label while the subscription loads', () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization}),
      asyncDelay: 1000,
    });

    render(<LabelWithPowerIcon id="sso">Auth</LabelWithPowerIcon>, {organization});

    expect(screen.getByText('Auth')).toBeInTheDocument();
    expect(screen.queryByTestId('power-icon')).not.toBeInTheDocument();
  });

  it('adds the power icon when the plan lacks the feature', () => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, plan: 'am3_team'})
    );

    render(<LabelWithPowerIcon id="sso">Auth</LabelWithPowerIcon>, {organization});

    expect(screen.getByText('Auth')).toBeInTheDocument();
    expect(screen.getByTestId('power-icon')).toBeInTheDocument();
  });
});
