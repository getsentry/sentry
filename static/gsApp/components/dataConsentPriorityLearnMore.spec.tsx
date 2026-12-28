import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {DataConsentPriorityLearnMore} from 'getsentry/components/dataConsentPriorityLearnMore';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

const DAY_MS = 24 * 60 * 60 * 1000;

describe('DataConsentPriorityLearnMore', () => {
  const organization = OrganizationFixture({
    access: ['org:billing'],
    dateCreated: new Date(Date.now() - 90 * DAY_MS).toISOString(),
  });

  beforeEach(() => {
    SubscriptionStore.init();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {},
    });
  });

  it('renders the banner when the subscription is available', async () => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, msaUpdatedForDataConsent: true})
    );

    render(<DataConsentPriorityLearnMore />, {organization});

    expect(await screen.findByText('Want better priority?')).toBeInTheDocument();
  });

  it('renders nothing when the subscription fails to load', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      statusCode: 500,
      body: {},
    });

    const {container} = render(<DataConsentPriorityLearnMore />, {organization});

    await waitFor(() =>
      expect(SubscriptionStore.errors[organization.slug]).toBeDefined()
    );
    expect(container).toBeEmptyDOMElement();
  });
});
