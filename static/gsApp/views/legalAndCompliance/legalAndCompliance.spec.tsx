import {OrganizationFixture} from 'sentry-fixture/organization';

import {PoliciesFixture} from 'getsentry-test/fixtures/policies';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen} from 'sentry-test/reactTestingLibrary';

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

  it('shows a loading indicator while the subscription loads', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization}),
    });

    render(<LegalAndCompliance />, {organization});

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(
      await screen.findByRole('heading', {name: 'Legal & Compliance'})
    ).toBeInTheDocument();
  });

  it('shows the page when the subscription loads', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization}),
    });

    render(<LegalAndCompliance />, {organization});

    expect(
      await screen.findByRole('heading', {name: 'Legal & Compliance'})
    ).toBeInTheDocument();
    expect(await screen.findByText('Terms & Conditions')).toBeInTheDocument();
    expect(screen.queryByTestId('loading-error')).not.toBeInTheDocument();
  });

  it('shows an error when the subscription fails to load', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      statusCode: 500,
    });

    render(<LegalAndCompliance />, {organization});

    expect(
      await screen.findByText('There was an error loading data.')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', {name: 'Legal & Compliance'})
    ).not.toBeInTheDocument();
  });
});
