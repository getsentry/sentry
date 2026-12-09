import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {PlanFixture} from 'getsentry/__fixtures__/plan';
import {DisabledSelectorItems} from 'getsentry/components/features/disabledSelectorItems';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

describe('DisabledSelectorItems', () => {
  const handleSelectRelative = jest.fn();

  it('renders extended relative periods for paid plan', () => {
    const organization = OrganizationFixture({slug: 'paid'});
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({
        organization,
        plan: 'mm2_b_100k',
        planDetails: PlanFixture({retentionDays: 90}),
      })
    );

    render(
      <DisabledSelectorItems
        shouldShowRelative
        shouldShowAbsolute
        handleSelectRelative={handleSelectRelative}
      >
        {items => (
          <div>
            {items.map(item => (
              <div key={item.value}>{item.label}</div>
            ))}
          </div>
        )}
      </DisabledSelectorItems>,
      {organization}
    );

    expect(screen.getByText('Last hour')).toBeInTheDocument();
    expect(screen.getByText('Last 14 days')).toBeInTheDocument();
    expect(screen.getByText('Last 30 days')).toBeInTheDocument();
    expect(screen.getByText('Last 90 days')).toBeInTheDocument();
    expect(screen.queryByText(/Start Trial/)).not.toBeInTheDocument();
  });

  it('renders upsell and not extended relative periods for free plan', () => {
    const organization = OrganizationFixture({slug: 'free'});
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({
        organization,
        plan: 'mm2_f',
        planDetails: PlanFixture({retentionDays: 30}),
      })
    );

    render(
      <DisabledSelectorItems
        shouldShowRelative
        shouldShowAbsolute
        handleSelectRelative={handleSelectRelative}
      >
        {items => (
          <div>
            {items.map(item => (
              <div key={item.value}>{item.label}</div>
            ))}
          </div>
        )}
      </DisabledSelectorItems>,
      {organization}
    );

    // The items must not wait for the upsell flow, they wrap the whole selector
    expect(screen.getByText('Last hour')).toBeInTheDocument();
    expect(screen.getByText('Last 14 days')).toBeInTheDocument();
    expect(screen.getByText('Last 30 days')).toBeInTheDocument();
    expect(screen.getByText('Last 90 days')).toBeInTheDocument();
    expect(screen.getByText(/Start Trial/)).toBeInTheDocument();
  });

  it('asks to confirm the trial each time the upsell item is picked', async () => {
    const organization = OrganizationFixture({
      slug: 'free-trial',
      access: ['org:billing'],
    });
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({
        organization,
        plan: 'mm2_f',
        planDetails: PlanFixture({retentionDays: 30}),
        canTrial: true,
      })
    );

    render(
      <DisabledSelectorItems
        shouldShowRelative
        shouldShowAbsolute
        handleSelectRelative={handleSelectRelative}
      >
        {items => (
          <div>
            {items.map(item => (
              <button key={item.value} onClick={item.onSelect}>
                {item.textValue}
              </button>
            ))}
          </div>
        )}
      </DisabledSelectorItems>,
      {organization}
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Last 90 days'}));
    expect(await screen.findByTestId('confirm-content')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));
    await waitFor(() =>
      expect(screen.queryByTestId('confirm-content')).not.toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole('button', {name: 'Last 90 days'}));
    expect(await screen.findByTestId('confirm-content')).toBeInTheDocument();
  });

  it('renders items after loading the subscription when it is not cached', async () => {
    const organization = OrganizationFixture({slug: 'free-unloaded'});
    const customerRequest = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({
        organization,
        plan: 'mm2_f',
        planDetails: PlanFixture({retentionDays: 30}),
      }),
    });

    render(
      <DisabledSelectorItems
        shouldShowRelative
        shouldShowAbsolute
        handleSelectRelative={handleSelectRelative}
      >
        {items => (
          <div>
            {items.map(item => (
              <div key={item.value}>{item.label}</div>
            ))}
          </div>
        )}
      </DisabledSelectorItems>,
      {organization}
    );

    expect(await screen.findByText(/Start Trial/)).toBeInTheDocument();
    expect(screen.getByText('Last hour')).toBeInTheDocument();
    expect(customerRequest).toHaveBeenCalledTimes(1);
  });

  it('does not render upsell when 90 day is not a relative option for free plan', () => {
    const organization = OrganizationFixture({slug: 'free'});
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({
        organization,
        plan: 'mm2_f',
        planDetails: PlanFixture({retentionDays: 30}),
      })
    );

    render(
      <DisabledSelectorItems
        shouldShowRelative
        shouldShowAbsolute
        handleSelectRelative={handleSelectRelative}
        relativePeriods={{
          '1h': 'Last hour',
          '24h': 'Last 24 hours',
          '7d': 'Last 7 days',
          '14d': 'Last 14 days',
          '30d': 'Last 30 days',
        }}
      >
        {items => (
          <div>
            {items.map(item => (
              <div key={item.value}>{item.label}</div>
            ))}
          </div>
        )}
      </DisabledSelectorItems>,
      {organization}
    );

    expect(screen.getByText('Last hour')).toBeInTheDocument();
    expect(screen.getByText('Last 24 hours')).toBeInTheDocument();
    expect(screen.getByText('Last 7 days')).toBeInTheDocument();
    expect(screen.getByText('Last 14 days')).toBeInTheDocument();
    expect(screen.getByText('Last 30 days')).toBeInTheDocument();

    // 90 days is not provided as an option so do not include the upsell
    expect(screen.queryByText('Last 90 days')).not.toBeInTheDocument();
    expect(screen.queryByText(/Start Trial/)).not.toBeInTheDocument();
  });
});
