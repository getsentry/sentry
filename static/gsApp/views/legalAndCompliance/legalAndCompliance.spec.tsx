import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import LegalAndCompliance from 'getsentry/views/legalAndCompliance/legalAndCompliance';

describe('LegalAndCompliance', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    SubscriptionStore.init();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/policies/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      body: {},
    });
  });

  it('shows the page after retrying when the subscription fails to load', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      statusCode: 500,
      body: {},
    });

    render(<LegalAndCompliance />, {organization});
    const retryButton = await screen.findByRole('button', {name: 'Retry'});
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization}),
    });
    await userEvent.click(retryButton);

    expect(
      await screen.findByRole('heading', {name: 'Legal & Compliance'})
    ).toBeInTheDocument();
  });
});
