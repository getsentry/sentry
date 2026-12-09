import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import type {Guide} from 'sentry/components/assistant/types';
import {ConfigStore} from 'sentry/stores/configStore';
import type {GuideStoreState} from 'sentry/stores/guideStore';

import {OrganizationHeader} from 'getsentry/components/organizationHeader';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

const mockGuideState = {} as GuideStoreState;
jest.mock('sentry/stores/guideStore', () => ({
  GuideStore: {getState: () => mockGuideState},
}));

describe('OrganizationHeader', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    SubscriptionStore.init();
  });

  afterEach(() => {
    delete window.pendo;
  });

  it('checks no prompts for a subscription that cannot have a banner', async () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));
    const promptsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {},
    });

    const {container} = render(<OrganizationHeader organization={organization} />, {
      organization,
    });

    // Let a banner that was wrongly asked for load and check its prompts
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(promptsRequest).not.toHaveBeenCalled();
    expect(container).toBeEmptyDOMElement();
  });

  it('loads the banner for a subscription that is past due', async () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, plan: 'am1_team', isPastDue: true})
    );
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {},
    });

    render(<OrganizationHeader organization={organization} />, {organization});

    expect(await screen.findByTestId('banner-alert-past-due')).toBeInTheDocument();
  });

  it('loads pendo', async () => {
    mockGuideState.currentGuide = null;
    const organization = OrganizationFixture({slug: 'forced-trial', orgRole: 'admin'});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_business_auf',
      onDemandMaxSpend: 1000,
      totalMembers: 26,
    });
    subscription.categories.errors!.reserved = 5_000_000;
    subscription.categories.transactions!.reserved = 10_000_001;
    subscription.planDetails.totalPrice = 100_000 * 12;
    SubscriptionStore.set(organization.slug, subscription);
    window.pendo = {initialize: jest.fn()};

    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/pendo-details/`,
      body: {userDetails: {fieldA: 'valueA'}, organizationDetails: {fieldB: 'valueB'}},
    });
    const user = ConfigStore.get('user');

    render(<OrganizationHeader organization={organization} />, {organization});

    await waitFor(() => {
      expect(window.pendo.initialize).toHaveBeenCalledWith({
        visitor: {
          id: `${organization.id}.${user.id}`,
          userId: user.id,
          role: 'admin',
          isDarkMode: false,
          fieldA: 'valueA',
        },
        account: expect.objectContaining({
          id: organization.id,
          hasOnDemandSpend: true,
          reservedErrors: 'indigo',
          reservedTransactions: 'violet',
          totalMembers: 'blue',
          arr: 'yellow',
          fieldB: 'valueB',
          plan: 'am1_business_auf',
        }),
        guides: {delay: false},
      });
    });
  });

  it('delays pendo guides if other guides are active', async () => {
    mockGuideState.currentGuide = {} as Guide;
    const organization = OrganizationFixture();
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    window.pendo = {initialize: jest.fn()};

    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/pendo-details/`,
      body: {userDetails: {fieldA: 'valueA'}, organizationDetails: {fieldB: 'valueB'}},
    });

    render(<OrganizationHeader organization={organization} />, {organization});

    await waitFor(() => {
      expect(window.pendo.initialize).toHaveBeenCalledWith(
        expect.objectContaining({guides: {delay: true}})
      );
    });
  });
});
