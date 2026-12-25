import {OrganizationFixture} from 'sentry-fixture/organization';

import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {OrgStatsBanner} from 'getsentry/overrides/orgStatsBanner';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {OnDemandBudgetMode} from 'getsentry/types';

describe('OrgStatsBanner', () => {
  let wrapper: any;

  beforeEach(() => {
    SubscriptionStore.init();
  });

  afterEach(() => {
    jest.clearAllMocks();
    if (wrapper) {
      wrapper.unmount();
    }
    wrapper = null;
  });

  it('renders empty if not self serve', () => {
    const organization = OrganizationFixture();
    const subscription = SubscriptionFixture({organization, canSelfServe: false});
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(wrapper.container).toBeEmptyDOMElement();
  });

  it('renders empty if business plan without usage exceeded', () => {
    const organization = OrganizationFixture();
    const subscription = SubscriptionFixture({organization, plan: 'am3_business'});
    SubscriptionStore.set(organization.slug, subscription);
    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(wrapper.container).toBeEmptyDOMElement();
  });

  it('renders increase event limit CTA for billing user', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_team',
      categories: {
        errors: MetricHistoryFixture({usageExceeded: false}),
        transactions: MetricHistoryFixture({usageExceeded: false}),
        attachments: MetricHistoryFixture({usageExceeded: true}),
      },
      canSelfServe: true,
    });
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(screen.getByText('Setup On-Demand')).toBeInTheDocument();
    expect(screen.getByText('Set up your on-demand budget')).toBeInTheDocument();
  });

  it('suggests a larger budget when only logs are over and there is a budget', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am3_team',
      onDemandBudgets: {
        enabled: true,
        budgetMode: OnDemandBudgetMode.SHARED,
        sharedMaxBudget: 100_00,
        onDemandSpendUsed: 100_00,
      },
    });
    subscription.categories.logBytes!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(screen.getByText('Increase your pay-as-you-go budget')).toBeInTheDocument();
  });

  it.each([{access: ['org:billing' as const]}, {access: []}])(
    'renders empty when only Size Analysis is over with access $access',
    ({access}) => {
      const organization = OrganizationFixture({access});
      const subscription = SubscriptionFixture({organization, plan: 'am3_team'});
      subscription.categories.sizeAnalyses!.usageExceeded = true;
      SubscriptionStore.set(organization.slug, subscription);

      wrapper = render(<OrgStatsBanner organization={organization} />);
      expect(wrapper.container).toBeEmptyDOMElement();
    }
  );

  it('still suggests a budget when errors are over with Size Analysis', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({organization, plan: 'am3_team'});
    subscription.categories.sizeAnalyses!.usageExceeded = true;
    subscription.categories.errors!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(screen.getByText('Set up your pay-as-you-go budget')).toBeInTheDocument();
  });

  it('renders request increase event limit CTA for non-billing user', () => {
    const organization = OrganizationFixture();
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_team',
      categories: {
        errors: MetricHistoryFixture({usageExceeded: false}),
        transactions: MetricHistoryFixture({usageExceeded: false}),
        attachments: MetricHistoryFixture({usageExceeded: true}),
      },
      canSelfServe: true,
    });
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(
      screen.getByRole('button', {name: 'Request Additional Quota'})
    ).toBeInTheDocument();
    expect(
      screen.getByText('Bump your Organization’s owner to bump your quota.')
    ).toBeInTheDocument();
  });

  it('renders start trial for billing user', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_f',
      categories: {
        errors: MetricHistoryFixture({usageExceeded: false}),
        transactions: MetricHistoryFixture({usageExceeded: false}),
        attachments: MetricHistoryFixture({usageExceeded: true}),
      },
      canSelfServe: true,
      canTrial: true,
    });
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(screen.getByText('Start Trial')).toBeInTheDocument();
    expect(screen.getByText('Try Sentry Business for Free')).toBeInTheDocument();
  });

  it('renders upgrade for billing user', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_f',
      categories: {
        errors: MetricHistoryFixture({usageExceeded: false}),
        transactions: MetricHistoryFixture({usageExceeded: false}),
        attachments: MetricHistoryFixture({usageExceeded: true}),
      },
      canSelfServe: true,
      canTrial: false,
    });
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(screen.getByText('Upgrade Plan')).toBeInTheDocument();
    expect(screen.getByText('Upgrade to Business')).toBeInTheDocument();
  });

  it('renders request upgrade for non-billing user', () => {
    const organization = OrganizationFixture();
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_f',
      categories: {
        errors: MetricHistoryFixture({usageExceeded: false}),
        transactions: MetricHistoryFixture({usageExceeded: false}),
        attachments: MetricHistoryFixture({usageExceeded: true}),
      },
      canSelfServe: true,
      canTrial: false,
    });
    SubscriptionStore.set(organization.slug, subscription);

    wrapper = render(<OrgStatsBanner organization={organization} />);
    expect(screen.getByText('Request Upgrade')).toBeInTheDocument();
    expect(screen.getByText('Request an Upgrade to Business')).toBeInTheDocument();
  });
});
