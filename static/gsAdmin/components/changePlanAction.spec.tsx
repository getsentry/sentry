import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';
import {selectEvent} from 'sentry-test/selectEvent';

import {ConfigStore} from 'sentry/stores/configStore';
import {DataCategory} from 'sentry/types/core';

import {triggerChangePlanAction} from 'admin/components/changePlanAction';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

describe('ChangePlanAction', () => {
  const mockOrg = OrganizationFixture({slug: 'org-slug'});
  const subscription = SubscriptionFixture({
    organization: mockOrg,
    plan: 'am3_business',
    billingInterval: 'monthly',
    categories: {
      errors: MetricHistoryFixture({
        category: DataCategory.ERRORS,
        reserved: 1000000,
        prepaid: 1000000,
        order: 1,
      }),
    },
  });
  const BILLING_CONFIG = BillingConfigFixture(PlanTier.ALL);

  beforeEach(() => {
    jest.clearAllMocks();
    MockApiClient.clearMockResponses();

    const user = UserFixture();
    user.permissions = new Set(['billing.provision']);
    ConfigStore.set('user', user);
    SubscriptionStore.set(mockOrg.slug, subscription);

    // Set up default subscription response
    MockApiClient.addMockResponse({
      url: `/customers/${mockOrg.slug}/`,
      body: subscription,
    });

    MockApiClient.addMockResponse({
      url: `/customers/${mockOrg.slug}/billing-config/`,
      body: BILLING_CONFIG,
      match: [MockApiClient.matchQuery({tier: 'all'})],
    });
  });

  async function openAndLoadModal(props = {}) {
    triggerChangePlanAction({
      subscription,
      organization: mockOrg,
      onSuccess: jest.fn(),
      partnerPlanId: null,
      ...props,
    });
    const modal = renderGlobalModal();
    expect(await screen.findByRole('button', {name: 'Change Plan'})).toBeInTheDocument();
    return modal;
  }

  it('loads the billing config and displays plan options', async () => {
    openAndLoadModal();

    // All tiers' plans load into a single list (no tabbed interface)
    expect(
      await screen.findByTestId('change-plan-label-am3_business')
    ).toBeInTheDocument();
    expect(screen.getByTestId('change-plan-label-am2_business')).toBeInTheDocument();

    // Selecting an AM3 plan shows its checkout categories (spans, not transactions)
    await userEvent.click(screen.getByRole('radio', {name: /am3_business\b/}));
    expect(screen.getByRole('combobox', {name: 'Spans'})).toBeInTheDocument();
    expect(
      screen.queryByRole('combobox', {name: 'Transactions'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('combobox', {name: 'Performance units'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('combobox', {name: 'Continuous profile hours'})
    ).not.toBeInTheDocument();

    // Selecting an AM2 plan swaps to its categories (performance units, not spans)
    await userEvent.click(screen.getByRole('radio', {name: /am2_business\b/}));
    expect(screen.getByRole('combobox', {name: 'Performance units'})).toBeInTheDocument();
    expect(screen.queryByRole('combobox', {name: 'Spans'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('combobox', {name: 'Transactions'})
    ).not.toBeInTheDocument();
  });

  it('switches between monthly and annual plans', async () => {
    await openAndLoadModal();

    expect(screen.getByRole('radio', {name: 'Monthly'})).toBeChecked();
    expect(screen.getByTestId('change-plan-label-am3_business')).toBeInTheDocument();
    expect(
      screen.queryByTestId('change-plan-label-am3_business_auf')
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('radio', {name: 'Annual (Upfront)'}));

    expect(screen.getByRole('radio', {name: 'Annual (Upfront)'})).toBeChecked();
    expect(screen.getByTestId('change-plan-label-am3_business_auf')).toBeInTheDocument();
    expect(
      screen.queryByTestId('change-plan-label-am3_business')
    ).not.toBeInTheDocument();
  });

  it('only displays current plan for NT customers', async () => {
    const ntSubscription = SubscriptionFixture({
      organization: mockOrg,
      plan: 'am2_business',
      partner: {
        externalId: '123',
        name: 'test',
        partnership: {id: 'NT', displayName: 'NT', supportNote: ''},
        isActive: true,
      },
      sponsoredType: 'NT',
    });
    SubscriptionStore.set(mockOrg.slug, ntSubscription);
    MockApiClient.addMockResponse({
      url: `/customers/${mockOrg.slug}/`,
      body: ntSubscription,
    });

    await openAndLoadModal({partnerPlanId: ntSubscription.plan});

    // Partner plans aren't modifiable, so only the existing plan is shown
    expect(
      await screen.findByTestId('change-plan-label-am2_business')
    ).toBeInTheDocument();
    expect(screen.getAllByRole('radio')).toHaveLength(1);
  });

  it('completes form submission flow', async () => {
    mockOrg.features = [];
    // Mock the PUT endpoint response
    const putMock = MockApiClient.addMockResponse({
      url: `/customers/${mockOrg.slug}/subscription/`,
      method: 'PUT',
      body: {success: true},
    });

    openAndLoadModal();

    // Select an AM3 plan from the flat list
    await userEvent.click(await screen.findByRole('radio', {name: /am3_business\b/}));

    // Select reserved volumes
    await selectEvent.select(screen.getByRole('combobox', {name: 'Errors'}), '100,000');
    await selectEvent.select(screen.getByRole('combobox', {name: 'Replays'}), '50');
    await selectEvent.select(screen.getByRole('combobox', {name: 'Spans'}), '10,000,000');
    await selectEvent.select(screen.getByRole('combobox', {name: 'Cron monitors'}), '1');
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Uptime monitors'}),
      '1'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Attachments (GB)'}),
      '1'
    );
    await selectEvent.select(screen.getByRole('combobox', {name: 'Logs (GB)'}), '5');
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Size analysis builds'}),
      '100'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Build distribution installs'}),
      '-1'
    );

    expect(screen.getByRole('button', {name: 'Change Plan'})).toBeEnabled();
    await userEvent.click(screen.getByRole('button', {name: 'Change Plan'}));

    // Verify the PUT API was called
    expect(putMock).toHaveBeenCalled();
    const requestData = putMock.mock.calls[0][1].data;
    expect(requestData).toHaveProperty('plan', 'am3_business');
  });

  it('rejects a ticket URL that is not http or https', async () => {
    const putMock = MockApiClient.addMockResponse({
      url: `/customers/${mockOrg.slug}/subscription/`,
      method: 'PUT',
      body: {success: true},
    });

    await openAndLoadModal();
    await userEvent.click(await screen.findByRole('radio', {name: /am3_business\b/}));
    const ticketUrl = screen.getByRole('textbox', {name: 'TicketUrl'});
    await userEvent.type(ticketUrl, 'ttp://example.com');
    await userEvent.click(screen.getByRole('button', {name: 'Change Plan'}));

    expect(await screen.findByText('Invalid ticket URL')).toBeInTheDocument();
    expect(putMock).not.toHaveBeenCalled();

    await userEvent.clear(ticketUrl);
    await userEvent.type(ticketUrl, 'https://example.com/ticket');
    expect(screen.queryByText('Invalid ticket URL')).not.toBeInTheDocument();
  });
});
