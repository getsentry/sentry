import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {
  fireEvent,
  renderGlobalModal,
  screen,
  userEvent,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {triggerProvisionSubscription} from 'admin/components/provisionSubscriptionAction';
import {RESERVED_BUDGET_QUOTA} from 'getsentry/constants';
import type {
  BillingMetricHistory,
  Plan,
  PlanLineItem,
  SharedLineItemPool,
  SubscriptionLineItem,
  UnitInfo,
} from 'getsentry/types';
import {BillingType} from 'getsentry/types';

const SEER_CREDITS_PACKAGE = 'b6266838-e0f3-47f8-9755-d8981065a4e8';
const LEGACY_SEER_PACKAGE = '95f96fd2-dd01-4c88-bc00-307748896ee6';

const COUNT: UnitInfo = {
  name: 'count',
  fullName: 'count',
  baseUnit: 'count',
  multiplier: 1,
};

const errorsLineItem: PlanLineItem = {uid: 'errors-uid', plural: 'Errors', units: COUNT};
const attachmentsLineItem: PlanLineItem = {
  uid: 'attachments-uid',
  plural: 'Attachments',
  units: {name: 'GB', fullName: 'gigabytes', baseUnit: 'byte', multiplier: 1e9},
};
const seerCreditsLineItem: PlanLineItem = {
  uid: 'seer-credits-uid',
  plural: 'Seer Credits',
  units: COUNT,
};
const issueFixesLineItem: PlanLineItem = {
  uid: 'seer-autofix-uid',
  plural: 'Issue Fixes',
  units: COUNT,
};
const issueScansLineItem: PlanLineItem = {
  uid: 'seer-scanner-uid',
  plural: 'Issue Scans',
  units: COUNT,
};
const seerPool: SharedLineItemPool = {
  uid: 'seer-pool-uid',
  plural: 'Seer',
  lineItemUids: [issueFixesLineItem.uid, issueScansLineItem.uid],
};

function lineItemHistory(
  {uid}: PlanLineItem,
  params: Partial<BillingMetricHistory>
): SubscriptionLineItem {
  const {category: _category, ...history} = MetricHistoryFixture({
    paygCpe: null,
    ...params,
  });
  return {...history, uid};
}

describe('ProvisionSubscriptionPlatformModal', () => {
  const organization = OrganizationFixture();
  const legacyBillingConfig = BillingConfigFixture(PlanTier.ALL);
  const enterprisePlan = legacyBillingConfig.planList.find(
    plan => plan.id === 'am3_business_ent'
  )!;

  function platformPlan(
    packageUid: string,
    name: string,
    lineItems: PlanLineItem[],
    billingInterval: Plan['billingInterval'] = 'monthly',
    sharedLineItemPools: SharedLineItemPool[] = []
  ): Plan {
    return {
      ...enterprisePlan,
      id: `${packageUid}-${billingInterval === 'monthly' ? 1 : 12}`,
      name,
      billingInterval,
      lineItems,
      sharedLineItemPools,
    };
  }

  const seerCreditsLineItems = [errorsLineItem, attachmentsLineItem, seerCreditsLineItem];
  const seerCreditsPlan = platformPlan(
    SEER_CREDITS_PACKAGE,
    'AM3 Enterprise (Business), Seer Credits',
    seerCreditsLineItems
  );
  const legacySeerPlan = platformPlan(
    LEGACY_SEER_PACKAGE,
    'AM3 Enterprise (Business), Legacy Seer',
    [errorsLineItem, issueFixesLineItem, issueScansLineItem],
    'monthly',
    [seerPool]
  );
  const billingConfig = {
    ...legacyBillingConfig,
    planList: [
      seerCreditsPlan,
      platformPlan(
        SEER_CREDITS_PACKAGE,
        seerCreditsPlan.name,
        seerCreditsLineItems,
        'annual'
      ),
      legacySeerPlan,
    ],
  };

  // An annual deal on the Seer credits package, priced at $15,000 a year.
  const subscription = SubscriptionFixture({
    organization,
    plan: `${SEER_CREDITS_PACKAGE}-12`,
    planDetails: platformPlan(
      SEER_CREDITS_PACKAGE,
      seerCreditsPlan.name,
      seerCreditsLineItems,
      'annual'
    ),
    billingInterval: 'annual',
    type: BillingType.INVOICED,
    isManaged: true,
    hasMigratedToBillingPlatform: true,
    onDemandInvoicedManual: false,
    customPrice: 1_500_000,
    customPricePcss: 300_000,
    lineItems: [
      lineItemHistory(errorsLineItem, {
        reserved: 5_000_000,
        customPrice: 1_000_000,
        softCapType: 'ON_DEMAND',
      }),
      lineItemHistory(attachmentsLineItem, {reserved: 10, customPrice: 200_000}),
      lineItemHistory(seerCreditsLineItem, {reserved: 2_000_000, customPrice: 0}),
    ],
  });

  const endpoint = `/customers/${organization.slug}/provision-subscription/`;

  function setNumber(label: string, value: string) {
    fireEvent.change(screen.getByLabelText(label), {target: {value}});
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('fills in the contract and submits its line items', async () => {
    const provision = MockApiClient.addMockResponse({url: endpoint, method: 'POST'});
    triggerProvisionSubscription({
      subscription,
      orgId: organization.slug,
      onSuccess: jest.fn(),
      billingConfig,
    });
    renderGlobalModal();

    expect(await screen.findByLabelText('Reserved Errors')).toHaveValue(5_000_000);
    expect(screen.getByLabelText('Reserved Attachments (in gigabytes)')).toHaveValue(10);
    expect(screen.getByLabelText('Reserved Seer Credits')).toHaveValue(2_000_000);
    expect(screen.getByLabelText('Price for Errors')).toHaveValue(10_000);
    expect(screen.getByLabelText('Price for Seer Credits')).toHaveValue(0);
    expect(screen.getByLabelText('Annual Contract Value')).toHaveValue(15_000);

    setNumber('Reserved Seer Credits', '3000000');
    await userEvent.click(
      screen.getByRole('checkbox', {name: 'Apply Changes To Current Subscription'})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(provision).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({
        data: {
          plan: `${SEER_CREDITS_PACKAGE}-1`,
          billingInterval: 'annual',
          managed: true,
          type: BillingType.INVOICED,
          coterm: true,
          onDemandInvoicedManual: 'DISABLE',
          customPrice: 1_500_000,
          customPricePcss: 300_000,
          lineItems: [
            {
              uid: errorsLineItem.uid,
              reserved: 5_000_000,
              customPrice: 1_000_000,
              softCapType: 'ON_DEMAND',
            },
            {
              uid: attachmentsLineItem.uid,
              reserved: 10,
              customPrice: 200_000,
              softCapType: null,
            },
            {
              uid: seerCreditsLineItem.uid,
              reserved: 3_000_000,
              customPrice: 0,
              softCapType: null,
            },
          ],
        },
      })
    );
  });

  it('provisions a shared pool on a newly selected plan', async () => {
    const provision = MockApiClient.addMockResponse({url: endpoint, method: 'POST'});
    triggerProvisionSubscription({
      subscription,
      orgId: organization.slug,
      onSuccess: jest.fn(),
      billingConfig,
    });
    renderGlobalModal();

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Plan'}),
      `${legacySeerPlan.name} (${legacySeerPlan.id})`
    );

    // The contract's errors carry over. The Seer pool isn't on the contract.
    expect(screen.getByLabelText('Reserved Errors')).toHaveValue(5_000_000);
    expect(screen.getByLabelText('Reserved Budget for Seer')).toHaveValue(null);
    // Pool members are reserved and priced through their pool.
    expect(screen.queryByLabelText('Reserved Issue Fixes')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Price for Issue Fixes')).not.toBeInTheDocument();

    setNumber('Reserved Budget for Seer', '25');
    setNumber('Reserved Cost-Per-Event Issue Fixes', '0.5');
    setNumber('Reserved Cost-Per-Event Issue Scans', '0.25');
    setNumber('Price for Errors', '12000');
    setNumber('Price for Seer', '0');
    await userEvent.click(
      screen.getByRole('checkbox', {name: 'Apply Changes To Current Subscription'})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(provision).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({
        data: expect.objectContaining({
          plan: legacySeerPlan.id,
          lineItems: [
            {
              uid: errorsLineItem.uid,
              reserved: 5_000_000,
              customPrice: 1_200_000,
              softCapType: 'ON_DEMAND',
            },
            {uid: issueFixesLineItem.uid, reservedCpe: 50_000_000, softCapType: null},
            {uid: issueScansLineItem.uid, reservedCpe: 25_000_000, softCapType: null},
            {uid: seerPool.uid, reserved: 2_500, customPrice: 0},
          ],
        }),
      })
    );
  });

  it("fills in a monthly contract's shared pool", async () => {
    triggerProvisionSubscription({
      subscription: SubscriptionFixture({
        organization,
        plan: legacySeerPlan.id,
        planDetails: legacySeerPlan,
        billingInterval: 'monthly',
        type: BillingType.INVOICED,
        isManaged: true,
        hasMigratedToBillingPlatform: true,
        lineItems: [
          lineItemHistory(errorsLineItem, {reserved: 5_000_000, customPrice: 100_000}),
          lineItemHistory(issueFixesLineItem, {reserved: RESERVED_BUDGET_QUOTA}),
          lineItemHistory(issueScansLineItem, {reserved: RESERVED_BUDGET_QUOTA}),
        ],
        sharedLineItems: [
          {
            uid: seerPool.uid,
            reserved: 2_500,
            free: 0,
            reservedSpend: 0,
            customPrice: 50_000,
            lineItems: {
              [issueFixesLineItem.uid]: {reservedCpe: 50, reservedSpend: 0},
              [issueScansLineItem.uid]: {reservedCpe: 25, reservedSpend: 0},
            },
          },
        ],
      }),
      orgId: organization.slug,
      onSuccess: jest.fn(),
      billingConfig: {...billingConfig, planList: [legacySeerPlan]},
    });
    renderGlobalModal();

    // Prices are entered per year.
    expect(await screen.findByLabelText('Price for Errors')).toHaveValue(12_000);
    expect(screen.getByLabelText('Reserved Budget for Seer')).toHaveValue(25);
    expect(screen.getByLabelText('Price for Seer')).toHaveValue(6_000);
    expect(screen.getByLabelText('Reserved Cost-Per-Event Issue Fixes')).toHaveValue(0.5);
    expect(screen.getByLabelText('Reserved Cost-Per-Event Issue Scans')).toHaveValue(
      0.25
    );
  });

  it('sends PAYG rates and clears soft caps with a max spend', async () => {
    const provision = MockApiClient.addMockResponse({url: endpoint, method: 'POST'});
    triggerProvisionSubscription({
      subscription,
      orgId: organization.slug,
      onSuccess: jest.fn(),
      billingConfig,
    });
    renderGlobalModal();

    // The contract soft caps errors, which rules out a max spend.
    await selectEvent.clearAll(
      await screen.findByRole('combobox', {name: 'Soft Cap Type Errors'})
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Pay-as-you-go Max Spend Setting'}),
      'Shared'
    );

    expect(screen.getByRole('combobox', {name: 'Soft Cap Type Errors'})).toBeDisabled();
    setNumber('Pay-as-you-go Cost-Per-Event Errors', '0.0001');
    setNumber('Pay-as-you-go Cost-Per-Event Attachments', '0.25');
    await userEvent.click(
      screen.getByRole('checkbox', {name: 'Apply Changes To Current Subscription'})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(provision).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({
        data: expect.objectContaining({
          onDemandInvoicedManual: 'SHARED',
          lineItems: [
            expect.objectContaining({
              uid: errorsLineItem.uid,
              softCapType: null,
              paygCpe: 10_000,
            }),
            expect.objectContaining({
              uid: attachmentsLineItem.uid,
              softCapType: null,
              paygCpe: 25_000_000,
            }),
            {
              uid: seerCreditsLineItem.uid,
              reserved: 2_000_000,
              customPrice: 0,
              softCapType: null,
            },
          ],
        }),
      })
    );
  });

  it('refuses an annual contract value that is not the sum of the prices', async () => {
    const provision = MockApiClient.addMockResponse({url: endpoint, method: 'POST'});
    triggerProvisionSubscription({
      subscription,
      orgId: organization.slug,
      onSuccess: jest.fn(),
      billingConfig,
    });
    renderGlobalModal();

    await screen.findByLabelText('Price for Seer Credits');
    setNumber('Price for Seer Credits', '500');
    await userEvent.click(
      screen.getByRole('checkbox', {name: 'Apply Changes To Current Subscription'})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(
      await screen.findByText('Custom Price must be equal to sum of SKU prices')
    ).toBeInTheDocument();
    expect(provision).not.toHaveBeenCalled();
  });

  it('keeps the category form until the billing config has line items', async () => {
    triggerProvisionSubscription({
      subscription,
      orgId: organization.slug,
      onSuccess: jest.fn(),
      billingConfig: legacyBillingConfig,
    });
    renderGlobalModal();

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Plan'}),
      'Enterprise (Business) (am3_business_ent)'
    );
    expect(screen.getByLabelText('Reserved Errors')).toBeInTheDocument();
    expect(screen.queryByLabelText('Reserved Seer Credits')).not.toBeInTheDocument();
  });
});
