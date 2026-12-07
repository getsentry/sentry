import {OrganizationFixture} from 'sentry-fixture/organization';

import {PoliciesFixture} from 'getsentry-test/fixtures/policies';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import LegalAndCompliance from 'getsentry/views/legalAndCompliance/legalAndCompliance';

describe('LegalAndCompliance', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    SubscriptionStore.init();
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/policies/`,
      body: PoliciesFixture(),
    });
  });

  it('shows the page after retrying when the subscription request fails', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      statusCode: 500,
    });
    render(<LegalAndCompliance />, {organization});
    const retryButton = await screen.findByRole('button', {name: 'Retry'});
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/policies/`,
      body: PoliciesFixture(),
    });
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
