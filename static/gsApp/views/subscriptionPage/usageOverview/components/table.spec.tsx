import type {ReactElement} from 'react';
import moment from 'moment-timezone';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {CustomerUsageFixture} from 'getsentry-test/fixtures/customerUsage';
import {
  SubscriptionFixture,
  SubscriptionWithLegacySeerFixture,
} from 'getsentry-test/fixtures/subscription';
import {
  render as renderWithoutContainer,
  screen,
  userEvent,
  within,
} from 'sentry-test/reactTestingLibrary';

import {Container} from '@sentry/scraps/layout';

import {DataCategory} from 'sentry/types/dataCategory';

import {GIGABYTE, UNLIMITED_RESERVED} from 'getsentry/constants';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {LineItemTag, OnDemandBudgetMode} from 'getsentry/types';
import {UsageOverviewTable} from 'getsentry/views/subscriptionPage/usageOverview/components/table';

function render(ui: ReactElement) {
  jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1400);

  return renderWithoutContainer(<Container containerType="inline-size">{ui}</Container>);
}

describe('UsageOverviewTable', () => {
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({organization, plan: 'am3_business'});
  const usageData = CustomerUsageFixture();

  beforeEach(() => {
    organization.features = ['seer-billing'];
    organization.access = ['org:billing'];
    SubscriptionStore.set(organization.slug, subscription);
  });

  it('renders columns and buttons for billing users', async () => {
    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});
    expect(screen.getAllByRole('columnheader')).toHaveLength(3);
    expect(screen.getByRole('columnheader', {name: 'Usage'})).toBeInTheDocument();
    expect(
      screen.getByRole('columnheader', {name: 'Additional spend'})
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole('button', {name: /^View .+ usage$/i}).length
    ).toBeGreaterThan(0);
  });

  it('does not add an extra cell when hovering a product row', async () => {
    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    const attachmentsRow = screen.getByTestId('product-row-attachments');
    expect(within(attachmentsRow).getAllByRole('cell')).toHaveLength(3);

    await userEvent.hover(attachmentsRow);

    expect(within(attachmentsRow).getAllByRole('cell')).toHaveLength(3);
  });

  it('renders columns for non-billing users', async () => {
    organization.access = [];
    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});
    expect(screen.getAllByRole('columnheader')).toHaveLength(3);
    expect(screen.getByRole('columnheader', {name: 'Usage'})).toBeInTheDocument();
    expect(
      screen.getByRole('columnheader', {name: 'Additional spend'})
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole('button', {name: /^View .+ usage$/i}).length
    ).toBeGreaterThan(0);
  });

  it('renders columns for non-self-serve with PAYG support', async () => {
    const newSubscription = SubscriptionFixture({
      organization,
      plan: 'am3_business',
      supportsOnDemand: true,
      canSelfServe: false,
    });
    SubscriptionStore.set(organization.slug, newSubscription);
    render(
      <UsageOverviewTable
        subscription={newSubscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});
    expect(screen.getAllByRole('columnheader')).toHaveLength(3);
    expect(screen.getByRole('columnheader', {name: 'Usage'})).toBeInTheDocument();
    expect(
      screen.getByRole('columnheader', {name: 'Additional spend'})
    ).toBeInTheDocument();
  });

  it('does not render spend columns for non-self-serve without PAYG support', async () => {
    const newSubscription = SubscriptionFixture({
      organization,
      plan: 'am3_business',
      supportsOnDemand: false,
      canSelfServe: false,
    });
    SubscriptionStore.set(organization.slug, newSubscription);
    render(
      <UsageOverviewTable
        subscription={newSubscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});
    expect(screen.getAllByRole('columnheader')).toHaveLength(2);
    expect(screen.getByRole('columnheader', {name: 'Usage'})).toBeInTheDocument();
    expect(
      screen.queryByRole('columnheader', {name: 'Additional spend'})
    ).not.toBeInTheDocument();
  });

  it('renders table and panel based on subscription state', async () => {
    subscription.onDemandMaxSpend = 100_00;
    subscription.onDemandBudgets = {
      enabled: true,
      budgetMode: OnDemandBudgetMode.SHARED,
      sharedMaxBudget: 100_000,
      onDemandSpendUsed: 0,
    };

    subscription.categories.errors = {
      ...subscription.categories.errors!,
      free: 1000,
      usage: 6000,
      onDemandSpendUsed: 10_00,
      prepaid: 51_000,
    };
    subscription.categories.attachments = {
      ...subscription.categories.attachments!,
      prepaid: 25, // 25 GB
      reserved: 25,
      free: 0,
      usage: GIGABYTE / 2,
    };
    subscription.categories.spans = {
      ...subscription.categories.spans!,
      prepaid: 20_000_000,
      reserved: 20_000_000,
    };
    subscription.categories.replays = {
      ...subscription.categories.replays!,
      prepaid: UNLIMITED_RESERVED,
      usage: 500_000,
    };
    subscription.productTrials = [
      {
        category: DataCategory.PROFILE_DURATION,
        isStarted: true,
        reasonCode: 1001,
        startDate: moment().utc().subtract(10, 'days').format(),
        endDate: moment().utc().add(20, 'days').format(),
      },
      {
        category: DataCategory.PROFILE_DURATION_UI,
        isStarted: false,
        reasonCode: 1001,
        endDate: moment().utc().add(20, 'years').format(),
      },
    ];
    SubscriptionStore.set(organization.slug, subscription);

    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    // Errors usage and gifted units
    const errorsRow = screen.getByTestId('product-row-errors');
    expect(
      within(errorsRow).getByRole('cell', {name: '6K / 51K (1K gifted)'})
    ).toBeInTheDocument();
    expect(within(errorsRow).getByRole('cell', {name: '$10.00'})).toBeInTheDocument();

    // Attachments usage should be in the correct unit + above platform volume
    const attachmentsRow = screen.getByTestId('product-row-attachments');
    expect(
      within(attachmentsRow).getByRole('cell', {name: '500 MB / 25 GB'})
    ).toBeInTheDocument();
    expect(within(attachmentsRow).getByRole('cell', {name: '$6.00'})).toBeInTheDocument();

    // Reserved spans above platform volume
    const spansRow = screen.getByTestId('product-row-spans');
    expect(within(spansRow).getByRole('cell', {name: '0 / 20M'})).toBeInTheDocument();
    expect(within(spansRow).getByRole('cell', {name: '$32.00'})).toBeInTheDocument();

    // Unlimited usage for Replays
    const replaysRow = screen.getByTestId('product-row-replays');
    expect(within(replaysRow).getByRole('cell', {name: 'Unlimited'})).toBeInTheDocument();

    // Active product trial for Continuous Profile Hours
    const profileDurationRow = screen.getByTestId('product-row-profileDuration');
    expect(within(profileDurationRow).getByText('20 days left')).toBeInTheDocument();

    // Available product trial for Continuous Profile Hours UI
    const profileDurationUIRow = screen.getByTestId('product-row-profileDurationUI');
    expect(
      within(profileDurationUIRow).getByRole('button', {name: 'Start trial'})
    ).toBeInTheDocument();
  });

  it('renders table based on add-on state', async () => {
    const subWithSeer = SubscriptionWithLegacySeerFixture({organization});
    SubscriptionStore.set(organization.slug, subWithSeer);
    render(
      <UsageOverviewTable
        subscription={subWithSeer}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    expect(screen.getAllByRole('cell', {name: 'Seer'})).toHaveLength(1);
    expect(screen.getByRole('cell', {name: 'Issue Fixes'})).toBeInTheDocument();
    expect(screen.getByRole('cell', {name: 'Issue Scans'})).toBeInTheDocument();

    // We test it this way to ensure we don't show the cell with the proper display name or the raw DataCategory
    expect(screen.queryByRole('cell', {name: /Seer*Users/})).not.toBeInTheDocument();
    expect(screen.queryByRole('cell', {name: /Prevent*Reviews/})).not.toBeInTheDocument();
  });

  it('renders multi-category add-on sub-categories if unlimited', async () => {
    const sub = SubscriptionFixture({organization});
    sub.categories.seerAutofix = {
      ...sub.categories.seerAutofix!,
      reserved: UNLIMITED_RESERVED,
      prepaid: UNLIMITED_RESERVED,
    };
    sub.addOns!.legacySeer = {...sub.addOns!.legacySeer!, enabled: true};
    sub.addOns!.seer = {...sub.addOns!.seer!, isAvailable: false};

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    // issue fixes is unlimited
    const issueFixesRow = screen.getByTestId('product-row-seerAutofix');
    expect(
      within(issueFixesRow).getByRole('cell', {name: 'Unlimited'})
    ).toBeInTheDocument();

    // issue scans is 0 so is not rendered
    expect(screen.queryByRole('cell', {name: 'Issue Scans'})).not.toBeInTheDocument();

    // add-on is not rendered since at least one of its sub-categories is unlimited
    expect(screen.queryByRole('cell', {name: 'Seer'})).not.toBeInTheDocument();
  });

  it('renders multi-category add-on sub-categories if non-zero non-unlimited reserved volume', async () => {
    const sub = SubscriptionFixture({organization});
    sub.categories.seerAutofix = {
      ...sub.categories.seerAutofix!,
      reserved: 100,
      prepaid: 100,
    };
    sub.addOns!.legacySeer = {...sub.addOns!.legacySeer!, enabled: true};
    sub.addOns!.seer = {...sub.addOns!.seer!, isAvailable: false};

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    // issue fixes is non-zero, non-unlimited
    const issueFixesRow = screen.getByTestId('product-row-seerAutofix');
    expect(
      within(issueFixesRow).getByRole('cell', {name: '0 / 100'})
    ).toBeInTheDocument();

    // issue scans is 0 so is not rendered
    expect(screen.queryByRole('cell', {name: 'Issue Scans'})).not.toBeInTheDocument();

    // add-on is not rendered since at least one of its sub-categories is unlimited
    expect(screen.queryByRole('cell', {name: 'Seer'})).not.toBeInTheDocument();
  });

  it('renders singular category add-on if non-zero non-unlimited reserved volume', async () => {
    const sub = SubscriptionFixture({organization});
    sub.categories.seerUsers = {
      ...sub.categories.seerUsers!,
      reserved: 100,
      prepaid: 110,
      free: 10,
    };
    sub.addOns!.legacySeer = {...sub.addOns!.legacySeer!, isAvailable: false};
    sub.addOns!.seer = {...sub.addOns!.seer!, enabled: true};

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    const seerRow = screen.getByTestId('product-row-seer');
    expect(
      within(seerRow).getByRole('cell', {name: '0 / 110 active contributors (10 gifted)'})
    ).toBeInTheDocument();
  });

  it('renders add-on with missing metric history', async () => {
    subscription.addOns!.seer = {...subscription.addOns!.seer!, enabled: true};
    subscription.addOns!.legacySeer = {
      ...subscription.addOns!.legacySeer!,
      isAvailable: false,
    };
    delete subscription.categories.seerUsers;
    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );
    await screen.findByRole('columnheader', {name: 'Feature'});

    const seerRow = screen.getByTestId('product-row-seer');
    // nullifies everything
    expect(
      within(seerRow).getByRole('cell', {name: '0 active contributors'})
    ).toBeInTheDocument();
  });

  it('does not render data category with missing metric history', async () => {
    // NOTE(isabella): currently we only allow rendering of missing metric histories
    // for add-ons since we iterate through the subscription's metric histories (subscription.categories)
    // to render individual data category rows in the table
    delete subscription.categories.errors;
    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );
    await screen.findByRole('columnheader', {name: 'Feature'});

    expect(screen.queryByRole('cell', {name: 'Errors'})).not.toBeInTheDocument();
  });

  it('renders gifted-only monitors as enabled, not disabled', async () => {
    const sub = SubscriptionFixture({organization, plan: 'am3_business'});
    sub.categories.monitorSeats = {
      ...sub.categories.monitorSeats!,
      reserved: 0,
      free: 1,
      prepaid: 1,
    };
    sub.categories.uptime = {...sub.categories.uptime!, reserved: 0, free: 1, prepaid: 1};
    SubscriptionStore.set(organization.slug, sub);

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    // Gifted-only monitors should appear as enabled rows
    expect(screen.getByTestId('product-row-monitorSeats')).toBeInTheDocument();
    expect(
      screen.queryByTestId('product-row-disabled-monitorSeats')
    ).not.toBeInTheDocument();

    expect(screen.getByTestId('product-row-uptime')).toBeInTheDocument();
    expect(screen.queryByTestId('product-row-disabled-uptime')).not.toBeInTheDocument();
  });

  it('renders soft cap monitors as enabled, not disabled', async () => {
    const sub = SubscriptionFixture({organization, plan: 'am3_business'});
    sub.categories.monitorSeats = {
      ...sub.categories.monitorSeats!,
      reserved: 0,
      free: 0,
      prepaid: 0,
      softCapType: 'TRUE_FORWARD',
    };
    sub.categories.uptime = {
      ...sub.categories.uptime!,
      reserved: 0,
      free: 0,
      prepaid: 0,
      softCapType: 'TRUE_FORWARD',
    };
    SubscriptionStore.set(organization.slug, sub);

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    // Soft cap monitors should appear as enabled rows
    expect(screen.getByTestId('product-row-monitorSeats')).toBeInTheDocument();
    expect(
      screen.queryByTestId('product-row-disabled-monitorSeats')
    ).not.toBeInTheDocument();

    expect(screen.getByTestId('product-row-uptime')).toBeInTheDocument();
    expect(screen.queryByTestId('product-row-disabled-uptime')).not.toBeInTheDocument();
  });

  it('renders disabled product rows', async () => {
    // both profiling categories are disabled because there is no PAYG
    subscription.onDemandBudgets = {
      enabled: true,
      budgetMode: OnDemandBudgetMode.SHARED,
      sharedMaxBudget: 0,
      onDemandSpendUsed: 0,
    };
    subscription.productTrials = [
      {
        category: DataCategory.PROFILE_DURATION,
        isStarted: true,
        reasonCode: 1001,
        startDate: moment().utc().subtract(10, 'days').format(),
        endDate: moment().utc().add(20, 'days').format(),
      },
      {
        category: DataCategory.PROFILE_DURATION_UI,
        isStarted: false,
        reasonCode: 1001,
        endDate: moment().utc().add(20, 'years').format(),
      },
    ];

    render(
      <UsageOverviewTable
        subscription={subscription}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );
    await screen.findByRole('columnheader', {name: 'Feature'});

    // even though PAYG is 0, profile duration is still considered enabled because there is an active product trial
    const profileDurationRow = screen.getByTestId('product-row-profileDuration');
    expect(within(profileDurationRow).getByText('20 days left')).toBeInTheDocument();
    expect(within(profileDurationRow).getByText('Unlimited')).toBeInTheDocument();
    expect(
      screen.queryByTestId('product-row-disabled-profileDuration')
    ).not.toBeInTheDocument();

    const profileDurationUIRow = screen.getByTestId(
      'product-row-disabled-profileDurationUI'
    );
    expect(
      within(profileDurationUIRow).getByRole('button', {name: 'Start trial'})
    ).toBeInTheDocument();
    expect(screen.queryByTestId('product-row-profileDurationUI')).not.toBeInTheDocument();
  });

  it('renders disabled products after enabled products', async () => {
    const sub = SubscriptionFixture({organization, plan: 'am3_business'});
    sub.onDemandBudgets = {
      enabled: true,
      budgetMode: OnDemandBudgetMode.SHARED,
      sharedMaxBudget: 0,
      onDemandSpendUsed: 0,
    };
    SubscriptionStore.set(organization.slug, sub);

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    const allRows = screen.getAllByTestId(/^product-row/);
    const rowTestIds = allRows.map(row => row.getAttribute('data-test-id')!);

    const enabledRows = rowTestIds.filter(id => !id.startsWith('product-row-disabled-'));
    const disabledRows = rowTestIds.filter(id => id.startsWith('product-row-disabled-'));

    // Ensure the test is meaningful: there should be at least one of each
    expect(enabledRows.length).toBeGreaterThan(0);
    expect(disabledRows.length).toBeGreaterThan(0);

    // Find the index of the last enabled row and the first disabled row
    const lastEnabledIndex = rowTestIds.lastIndexOf(enabledRows[enabledRows.length - 1]!);
    const firstDisabledIndex = rowTestIds.indexOf(disabledRows[0]!);

    // All disabled rows must appear after all enabled rows
    expect(lastEnabledIndex).toBeLessThan(firstDisabledIndex);
  });

  it('renders a line item keyed by uid rather than a data category', async () => {
    const seerUsageUid = '0604d551-984d-408e-9bcd-4d490cf7dfc5';
    const sub = SubscriptionFixture({organization, plan: 'am3_business'});
    (sub.categories as Record<string, any>)[seerUsageUid] = {
      category: seerUsageUid,
      reserved: 0,
      prepaid: 0,
      free: 0,
      usage: 0,
      onDemandBudget: 0,
      onDemandQuantity: 0,
      onDemandSpendUsed: 0,
      customPrice: null,
      paygCpe: null,
      softCapType: null,
      usageExceeded: false,
      order: 1000,
      isDisabled: false,
    };
    sub.planDetails.categoryDisplayNames = {
      ...sub.planDetails.categoryDisplayNames,
      [seerUsageUid]: {plural: 'seer usage', singular: 'seer usage'},
    };
    SubscriptionStore.set(organization.slug, sub);

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    const row = screen.getByTestId(`product-row-${seerUsageUid}`);
    expect(within(row).getByText('Seer Usage')).toBeInTheDocument();
    expect(
      screen.queryByTestId(`product-row-disabled-${seerUsageUid}`)
    ).not.toBeInTheDocument();
  });

  it('does not render a line item tagged as gen AI usage', async () => {
    const seerCreditsUid = '0604d551-984d-408e-9bcd-4d490cf7dfc5';
    const sub = SubscriptionFixture({organization, plan: 'am3_business'});
    (sub.categories as Record<string, any>)[seerCreditsUid] = {
      category: seerCreditsUid,
      reserved: 500,
      prepaid: 500,
      free: 0,
      usage: 0,
      onDemandBudget: 0,
      onDemandQuantity: 0,
      onDemandSpendUsed: 0,
      customPrice: null,
      paygCpe: null,
      softCapType: null,
      usageExceeded: false,
      order: 1000,
      isDisabled: false,
      tags: [LineItemTag.GEN_AI_USAGE],
    };
    sub.planDetails.categoryDisplayNames = {
      ...sub.planDetails.categoryDisplayNames,
      [seerCreditsUid]: {plural: 'seer credits', singular: 'seer credit'},
    };
    SubscriptionStore.set(organization.slug, sub);

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    expect(screen.getByTestId('product-row-errors')).toBeInTheDocument();
    expect(screen.queryByTestId(`product-row-${seerCreditsUid}`)).not.toBeInTheDocument();
    expect(
      screen.queryByTestId(`product-row-disabled-${seerCreditsUid}`)
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Seer Credits')).not.toBeInTheDocument();
  });

  it('formats a micro-cent line item as dollars', async () => {
    const seerUsageUid = '0604d551-984d-408e-9bcd-4d490cf7dfc5';
    const sub = SubscriptionFixture({organization, plan: 'am3_business'});
    (sub.categories as Record<string, any>)[seerUsageUid] = {
      category: seerUsageUid,
      reserved: 500_000_000,
      prepaid: 500_000_000,
      free: 0,
      usage: 123_000_000,
      onDemandBudget: 0,
      onDemandQuantity: 0,
      onDemandSpendUsed: 0,
      customPrice: null,
      paygCpe: null,
      softCapType: null,
      usageExceeded: false,
      order: 1000,
      isDisabled: false,
    };
    sub.planDetails.categoryDisplayNames = {
      ...sub.planDetails.categoryDisplayNames,
      [seerUsageUid]: {
        plural: 'seer usage',
        singular: 'seer usage',
        unitType: 'microCents',
      },
    };
    SubscriptionStore.set(organization.slug, sub);

    render(
      <UsageOverviewTable
        subscription={sub}
        organization={organization}
        usageData={usageData}
        onRowClick={jest.fn()}
        selectedProduct={DataCategory.ERRORS}
      />
    );

    await screen.findByRole('columnheader', {name: 'Feature'});

    const row = screen.getByTestId(`product-row-${seerUsageUid}`);
    expect(within(row).getByText('$1.23 / $5')).toBeInTheDocument();
  });
});
