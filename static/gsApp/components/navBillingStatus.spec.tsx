import {MemberFixture} from 'sentry-fixture/member';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {TeamFixture} from 'sentry-fixture/team';

import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {resetMockDate, setMockDate} from 'sentry-test/utils';

import {DataCategory} from 'sentry/types/core';

import {PrimaryNavigationQuotaExceeded} from 'getsentry/components/navBillingStatus';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {LineItemTag, OnDemandBudgetMode} from 'getsentry/types';

// Jun 06 2022 - with milliseconds
const MOCK_TODAY = 1654492173000;

//  prompts activity timestamps do not include milliseconds
const MOCK_PERIOD_START = 1652140800; // May 10 2022
const MOCK_BEFORE_PERIOD_START = 1652054400; // May 09 2022

const BILLING_MEMBERS_QUERY = 'scope:"org:billing" isInvited:false';
const UNNAMED_RECIPIENTS =
  "Your organization's Owners and Billing members will get an email asking them to increase your quota.";

describe('PrimaryNavigationQuotaExceeded', () => {
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({
    organization,
    plan: 'am3_business',
    onDemandPeriodStart: '2022-05-10',
    onDemandPeriodEnd: '2022-06-09',
  });
  let promptMock: jest.Mock;
  let requestUpgradeMock: jest.Mock;
  let customerPutMock: jest.Mock;

  beforeEach(() => {
    setMockDate(MOCK_TODAY);
    localStorage.clear();
    organization.access = [];
    subscription.categories.errors!.usageExceeded = true;
    subscription.categories.replays!.usageExceeded = true;
    subscription.categories.spans!.usageExceeded = true;
    subscription.categories.monitorSeats!.usageExceeded = true;
    subscription.categories.profileDuration!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, subscription);
    MockApiClient.clearMockResponses();

    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/teams/`,
      body: [TeamFixture()],
    });
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/projects/`,
      body: [ProjectFixture()],
    });
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {},
    });
    promptMock = MockApiClient.addMockResponse({
      method: 'PUT',
      url: `/organizations/${organization.slug}/prompts-activity/`,
    });
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/members/`,
      body: [],
    });
    requestUpgradeMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: `/organizations/${organization.slug}/event-limit-increase-request/`,
      body: {},
    });
    customerPutMock = MockApiClient.addMockResponse({
      method: 'PUT',
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization}),
    });

    // set localStorage to prevent auto-popup
    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors-replays-spans-profileDuration') // exceeded categories
    );
    localStorage.setItem(
      `billing-status-last-shown-date-${organization.id}`,
      JSON.stringify('2022-06-06T05:09:33.000Z') // MOCK_TODAY
    );
  });

  afterEach(() => {
    resetMockDate();
  });

  function mockBillingMembers(
    response: Parameters<typeof MockApiClient.addMockResponse>[0]
  ) {
    return MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/members/`,
      match: [MockApiClient.matchQuery({query: BILLING_MEMBERS_QUERY})],
      ...response,
    });
  }

  function assertLocalStorageStateAfterAutoOpen() {
    expect(
      localStorage.getItem(`billing-status-last-shown-categories-${organization.id}`)
    ).toBe(JSON.stringify('errors-replays-spans-profileDuration'));
    expect(
      localStorage.getItem(`billing-status-last-shown-date-${organization.id}`)
    ).toBe(JSON.stringify('2022-06-06T05:09:33.000Z'));
  }

  it('should render for multiple categories', async () => {
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    // doesn't show categories with <=1 reserved tier and no PAYG
    expect(
      screen.getByText(
        /You have used up your quota for errors, replays, spans, and continuous profile hours. Monitoring and new data for these features are paused until your quota resets./
      )
    ).toBeInTheDocument();
    expect(screen.queryByText(/cron monitors/)).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: 'Dismiss alert for the rest of the billing cycle',
      })
    ).toBeInTheDocument();
  });

  it('should render for single category', async () => {
    const newSub = SubscriptionFixture({organization, plan: 'am3_team'});
    newSub.categories.errors!.usageExceeded = true;
    newSub.categories.monitorSeats!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, newSub);
    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors') // exceeded categories
    );
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));

    expect(await screen.findByText('Error Quota Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(
        /You have used up your quota for errors. Monitoring and new data are paused until your quota resets./
      )
    ).toBeInTheDocument(); // doesn't show categories with <=1 reserved tier and no PAYG
    expect(
      screen.getByRole('button', {
        name: 'Dismiss alert for the rest of the billing cycle',
      })
    ).toBeInTheDocument();
  });

  it('should not render for zero categories', () => {
    const newSub = SubscriptionFixture({organization, plan: 'am3_team'});
    // these categories are PAYG categories and there is no PAYG, so they should not trigger the alert
    newSub.categories.monitorSeats!.usageExceeded = true;
    newSub.categories.profileDuration!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, newSub);
    localStorage.clear();
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(
      screen.queryByRole('button', {name: 'Billing Status'})
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Quotas Exceeded')).not.toBeInTheDocument();
  });

  it('should not render when only Seer credits are exceeded', () => {
    const seerCreditsUid = '8ee96181-c10a-4fe1-8e00-08af59522463' as DataCategory;
    const newSub = SubscriptionFixture({organization, plan: 'am3_business'});
    newSub.categories[seerCreditsUid] = MetricHistoryFixture({
      category: seerCreditsUid,
      usageExceeded: true,
      tags: [LineItemTag.GEN_AI_USAGE],
    });
    SubscriptionStore.set(organization.slug, newSub);
    localStorage.clear();
    const promptsActivityMock = MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {},
    });
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // no overage prompt to look up, so the nav never shows the alert
    expect(promptsActivityMock).not.toHaveBeenCalled();
    expect(
      screen.queryByRole('button', {name: 'Billing Status'})
    ).not.toBeInTheDocument();
  });

  it('should render PAYG categories when there is shared PAYG', async () => {
    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors-replays-spans-monitorSeats-profileDuration') // exceeded categories
    );
    subscription.onDemandMaxSpend = 100;
    SubscriptionStore.set(organization.slug, subscription);
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(
        /You have used up your quota for errors, replays, spans, and continuous profile hours./
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText(/You have also reached your quota for cron monitors./)
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: 'Dismiss alert for the rest of the billing cycle',
      })
    ).toBeInTheDocument();

    // reset
    subscription.onDemandMaxSpend = 0;
  });

  it('should render PAYG categories with per category PAYG', async () => {
    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors-replays-spans-monitorSeats-profileDuration') // exceeded categories
    );
    subscription.onDemandBudgets = {
      budgetMode: OnDemandBudgetMode.PER_CATEGORY,
      budgets: {monitorSeats: 100},
      usedSpends: {},
      enabled: true,
    };
    SubscriptionStore.set(organization.slug, subscription);
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(
        /You have used up your quota for errors, replays, spans, and continuous profile hours./
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText(/You have also reached your quota for cron monitors./)
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: 'Dismiss alert for the rest of the billing cycle',
      })
    ).toBeInTheDocument();

    // reset
    subscription.onDemandMaxSpend = 0;
    subscription.onDemandBudgets = undefined;
  });

  it('should not render for managed orgs', () => {
    subscription.canSelfServe = false;
    SubscriptionStore.set(organization.slug, subscription);
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(
      screen.queryByRole('button', {name: 'Billing Status'})
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Quotas Exceeded')).not.toBeInTheDocument();

    // reset
    subscription.canSelfServe = true;
  });

  it('should update prompts when dismissed', async () => {
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();

    // stop the alert from animating
    await userEvent.click(
      screen.getByRole('button', {
        name: 'Dismiss alert for the rest of the billing cycle',
      })
    );
    expect(promptMock).toHaveBeenCalledTimes(4); // one for each category
  });

  it('should update prompts when non-billing user takes action', async () => {
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    expect(screen.getByText('Request Additional Quota')).toBeInTheDocument();

    // click the button
    await userEvent.click(screen.getByText('Request Additional Quota'));
    expect(promptMock).toHaveBeenCalledTimes(4);
    expect(requestUpgradeMock).toHaveBeenCalled();
  });

  it('should list billing members who receive the quota request', async () => {
    mockBillingMembers({
      body: [
        MemberFixture({id: '1', email: 'owner@example.com'}),
        MemberFixture({id: '2', email: 'billing@example.com'}),
      ],
    });
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    // Wait for the names: the sentence without them shows while the query loads.
    expect(await screen.findByRole('link', {name: 'owner@example.com'})).toHaveAttribute(
      'href',
      'mailto:owner@example.com'
    );
    expect(
      screen.getByText(/will get an email asking them to increase your quota/)
    ).toHaveTextContent(
      "Your organization's Owners and Billing members (owner@example.com, billing@example.com) will get an email asking them to increase your quota."
    );
  });

  it('should list three billing members and count the rest', async () => {
    mockBillingMembers({
      body: [1, 2, 3, 4, 5].map(n =>
        MemberFixture({id: String(n), email: `billing${n}@example.com`})
      ),
    });
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    await screen.findByRole('link', {name: 'billing1@example.com'});
    expect(
      screen.getByText(/will get an email asking them to increase your quota/)
    ).toHaveTextContent(
      "Your organization's Owners and Billing members (billing1@example.com, billing2@example.com, billing3@example.com, and 2 more) will get an email asking them to increase your quota."
    );
    expect(
      screen.queryByRole('link', {name: 'billing4@example.com'})
    ).not.toBeInTheDocument();
  });

  it('should say nobody will get the request when there are no billing members', async () => {
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText(/nobody will get this request/)).toHaveTextContent(
      'Your organization has no active Owners or Billing members, so nobody will get this request. Contact us at support@sentry.io for help.'
    );
    expect(screen.getByRole('link', {name: 'support@sentry.io'})).toHaveAttribute(
      'href',
      'mailto:support@sentry.io'
    );
    expect(screen.queryByText(UNNAMED_RECIPIENTS)).not.toBeInTheDocument();
  });

  it('should not name recipients while billing members load', async () => {
    let releaseMembers!: () => void;
    mockBillingMembers({
      body: [MemberFixture({id: '1', email: 'owner@example.com'})],
      asyncDelay: new Promise<void>(resolve => {
        releaseMembers = resolve;
      }),
    });
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText(UNNAMED_RECIPIENTS)).toBeInTheDocument();
    expect(screen.queryByText(/nobody will get this request/)).not.toBeInTheDocument();

    releaseMembers();
    expect(
      await screen.findByRole('link', {name: 'owner@example.com'})
    ).toBeInTheDocument();
  });

  it('should not name recipients when billing members fail to load', async () => {
    const membersMock = mockBillingMembers({
      statusCode: 403,
      body: {detail: 'You do not have permission to perform this action.'},
    });
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    await waitFor(() => expect(membersMock).toHaveBeenCalled());
    expect(await screen.findByText(UNNAMED_RECIPIENTS)).toBeInTheDocument();
    expect(screen.queryByText(/nobody will get this request/)).not.toBeInTheDocument();
    expect(screen.getByText('Request Additional Quota')).toBeInTheDocument();
  });

  it('should not list billing members for billing users', async () => {
    organization.access = ['org:billing'];
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    expect(screen.queryByText(/Billing members/)).not.toBeInTheDocument();
  });

  it('should not list billing members for upgrade requests', async () => {
    const freeSub = SubscriptionFixture({organization, plan: 'am3_f', canTrial: false});
    freeSub.categories.errors!.usageExceeded = true;
    freeSub.categories.replays!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, freeSub);
    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors-replays')
    );
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Request Upgrade')).toBeInTheDocument();
    expect(screen.queryByText(/Billing members/)).not.toBeInTheDocument();
  });

  it('should update prompts when billing user on free plan takes action', async () => {
    organization.access = ['org:billing'];
    const freeSub = SubscriptionFixture({organization, plan: 'am3_f'});
    freeSub.categories.errors!.usageExceeded = true;
    freeSub.categories.replays!.usageExceeded = true;
    SubscriptionStore.set(organization.slug, freeSub);
    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors-replays')
    );
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/customers/${organization.slug}/`,
      body: freeSub,
    });

    render(<PrimaryNavigationQuotaExceeded organization={organization} />);

    // open the alert
    await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    expect(screen.getByText('Start Trial')).toBeInTheDocument();

    // click the button
    await userEvent.click(screen.getByText('Start Trial'));
    expect(promptMock).toHaveBeenCalledTimes(2);
    expect(customerPutMock).toHaveBeenCalled();
  });

  it('should auto open based on localStorage', async () => {
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(
      await screen.findByRole('button', {name: 'Billing Status'})
    ).toBeInTheDocument();
    expect(screen.queryByText('Quotas Exceeded')).not.toBeInTheDocument();

    localStorage.clear();
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(
      await screen.findByRole('button', {name: 'Billing Status'})
    ).toBeInTheDocument();
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    assertLocalStorageStateAfterAutoOpen();
  });

  it('should not auto open if explicitly dismissed', async () => {
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {
        features: {
          errors_overage_alert: {snoozed_ts: MOCK_PERIOD_START},
          replays_overage_alert: {snoozed_ts: MOCK_PERIOD_START},
          spans_overage_alert: {snoozed_ts: MOCK_PERIOD_START},
          profile_duration_overage_alert: {snoozed_ts: MOCK_PERIOD_START},
        },
      }, // dismissed at beginning of billing cycle
    });
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(
      await screen.findByRole('button', {name: 'Billing Status'})
    ).toBeInTheDocument();
    expect(screen.queryByText('Quotas Exceeded')).not.toBeInTheDocument();

    // even when localStorage is cleared, the alert should not show
    localStorage.clear();
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(
      await screen.findByRole('button', {name: 'Billing Status'})
    ).toBeInTheDocument();
    expect(screen.queryByText('Quotas Exceeded')).not.toBeInTheDocument();
    expect(localStorage).toHaveLength(0);
  });

  it('should auto open if explicitly dismissed before current billing cycle', async () => {
    MockApiClient.addMockResponse({
      method: 'GET',
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {
        features: {
          errors_overage_alert: {snoozed_ts: MOCK_BEFORE_PERIOD_START},
          replays_overage_alert: {snoozed_ts: MOCK_BEFORE_PERIOD_START},
          spans_overage_alert: {snoozed_ts: MOCK_BEFORE_PERIOD_START},
        },
      }, // dismissed on last day before current billing cycle
    });
    localStorage.clear();
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
  });

  it('should auto open the alert when categories have changed', async () => {
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(screen.queryByText('Quotas Exceeded')).not.toBeInTheDocument();

    localStorage.setItem(
      `billing-status-last-shown-categories-${organization.id}`,
      JSON.stringify('errors-replays')
    ); // spans not included, so alert should show even though last opened "today"
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    assertLocalStorageStateAfterAutoOpen();
  });

  it('should auto open the alert when more than a day has passed (deprecated date format)', async () => {
    localStorage.setItem(
      `billing-status-last-shown-date-${organization.id}`,
      JSON.stringify('Sun Jun 05 2022')
    ); // more than a day, so alert should show even though categories haven't changed
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    assertLocalStorageStateAfterAutoOpen();
  });

  it('should auto open the alert when the last shown date is before the current usage cycle started (deprecated date format)', async () => {
    localStorage.setItem(
      `billing-status-last-shown-date-${organization.id}`,
      JSON.stringify('Sun May 29 2022')
    ); // last seen before current usage cycle started, so alert should show even though categories haven't changed
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    assertLocalStorageStateAfterAutoOpen();
  });

  it('should auto open the alert when more than a day has passed (ISO date format)', async () => {
    localStorage.setItem(
      `billing-status-last-shown-date-${organization.id}`,
      JSON.stringify('2022-06-05T15:00:32.000Z')
    ); // more than a day, so alert should show even though categories haven't changed
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    assertLocalStorageStateAfterAutoOpen();
  });

  it('should auto open the alert when the last shown date is before the current usage cycle started (ISO date format))', async () => {
    localStorage.setItem(
      `billing-status-last-shown-date-${organization.id}`,
      JSON.stringify('2022-05-29T05:09:33.000Z')
    ); // last seen before current usage cycle started, so alert should show even though categories haven't changed
    render(<PrimaryNavigationQuotaExceeded organization={organization} />);
    expect(await screen.findByText('Quotas Exceeded')).toBeInTheDocument();
    assertLocalStorageStateAfterAutoOpen();
  });

  describe('PAYG ineligible categories', () => {
    it('should render Size Analysis quota exceeded with Contact Sales CTA', async () => {
      const newSub = SubscriptionFixture({organization, plan: 'am3_business'});
      // Add SIZE_ANALYSIS category with usageExceeded
      newSub.categories.sizeAnalyses = MetricHistoryFixture({
        category: DataCategory.SIZE_ANALYSIS,
        reserved: 100,
        prepaid: 100,
        usageExceeded: true,
        order: 20,
      });
      // Clear other exceeded flags
      for (const key of Object.keys(newSub.categories) as Array<
        keyof typeof newSub.categories
      >) {
        if (key !== 'sizeAnalyses' && newSub.categories[key]) {
          newSub.categories[key].usageExceeded = false;
        }
      }
      SubscriptionStore.set(organization.slug, newSub);
      localStorage.setItem(
        `billing-status-last-shown-categories-${organization.id}`,
        JSON.stringify('sizeAnalyses')
      );

      render(<PrimaryNavigationQuotaExceeded organization={organization} />);

      await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));

      expect(
        await screen.findByText('Size Analysis Builds - Quota Exceeded')
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          /Your organization has used your full quota of size analysis builds this billing period/
        )
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          /contact sales to discuss custom pricing available on the Enterprise plan/
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Contact Sales'})).toHaveAttribute(
        'href',
        'mailto:sales@sentry.io'
      );
      expect(
        screen.getByRole('button', {
          name: 'Dismiss alert for the rest of the billing cycle',
        })
      ).toBeInTheDocument();
    });

    it('should render Build Distribution quota exceeded with Contact Sales CTA', async () => {
      const newSub = SubscriptionFixture({organization, plan: 'am3_business'});
      // Add INSTALLABLE_BUILD category with usageExceeded
      newSub.categories.installableBuilds = MetricHistoryFixture({
        category: DataCategory.INSTALLABLE_BUILD,
        reserved: 25000,
        prepaid: 25000,
        usageExceeded: true,
        order: 21,
      });
      // Clear other exceeded flags
      for (const key of Object.keys(newSub.categories) as Array<
        keyof typeof newSub.categories
      >) {
        if (key !== 'installableBuilds' && newSub.categories[key]) {
          newSub.categories[key].usageExceeded = false;
        }
      }
      SubscriptionStore.set(organization.slug, newSub);
      localStorage.setItem(
        `billing-status-last-shown-categories-${organization.id}`,
        JSON.stringify('installableBuilds')
      );

      render(<PrimaryNavigationQuotaExceeded organization={organization} />);

      await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));

      expect(
        await screen.findByText('Build Distribution Installs - Quota Exceeded')
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          /Your organization has used your full quota of build distribution installs this billing period/
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Contact Sales'})).toHaveAttribute(
        'href',
        'mailto:sales@sentry.io'
      );
    });

    it('should render both PAYG ineligible categories exceeded', async () => {
      const newSub = SubscriptionFixture({organization, plan: 'am3_business'});
      // Add both PAYG ineligible categories with usageExceeded
      newSub.categories.sizeAnalyses = MetricHistoryFixture({
        category: DataCategory.SIZE_ANALYSIS,
        reserved: 100,
        prepaid: 100,
        usageExceeded: true,
        order: 20,
      });
      newSub.categories.installableBuilds = MetricHistoryFixture({
        category: DataCategory.INSTALLABLE_BUILD,
        reserved: 25000,
        prepaid: 25000,
        usageExceeded: true,
        order: 21,
      });
      // Clear other exceeded flags
      for (const key of Object.keys(newSub.categories) as Array<
        keyof typeof newSub.categories
      >) {
        if (
          key !== 'sizeAnalyses' &&
          key !== 'installableBuilds' &&
          newSub.categories[key]
        ) {
          newSub.categories[key].usageExceeded = false;
        }
      }
      SubscriptionStore.set(organization.slug, newSub);
      localStorage.setItem(
        `billing-status-last-shown-categories-${organization.id}`,
        JSON.stringify('sizeAnalyses-installableBuilds')
      );

      render(<PrimaryNavigationQuotaExceeded organization={organization} />);

      await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));

      expect(
        await screen.findByText(
          'Size Analysis Builds and Build Distribution Installs - Quota Exceeded'
        )
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          /Your organization has used your full quota of size analysis builds and build distribution installs this billing period/
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Contact Sales'})).toHaveAttribute(
        'href',
        'mailto:sales@sentry.io'
      );
    });

    describe('profiling outside the shared PAYG budget', () => {
      function setUpProfilingExceeded({
        features,
        budgetMode,
      }: {
        budgetMode: OnDemandBudgetMode;
        features: string[];
      }) {
        const paygOrg = OrganizationFixture({...organization, features});
        const newSub = SubscriptionFixture({
          organization: paygOrg,
          plan: 'am3_business',
          onDemandMaxSpend: 10_000,
          onDemandBudgets:
            budgetMode === OnDemandBudgetMode.SHARED
              ? {
                  budgetMode: OnDemandBudgetMode.SHARED,
                  sharedMaxBudget: 10_000,
                  onDemandSpendUsed: 0,
                  enabled: true,
                }
              : {
                  budgetMode: OnDemandBudgetMode.PER_CATEGORY,
                  budgets: {profileDuration: 10_000},
                  usedSpends: {},
                  enabled: true,
                },
        });
        for (const key of Object.keys(newSub.categories) as Array<
          keyof typeof newSub.categories
        >) {
          if (newSub.categories[key]) {
            newSub.categories[key].usageExceeded = key === 'profileDuration';
          }
        }
        SubscriptionStore.set(paygOrg.slug, newSub);
        localStorage.setItem(
          `billing-status-last-shown-categories-${paygOrg.id}`,
          JSON.stringify('profileDuration')
        );
        return paygOrg;
      }

      it('should tell flagged orgs with a shared budget to contact support', async () => {
        const paygOrg = setUpProfilingExceeded({
          features: ['profiling-payg-ineligible'],
          budgetMode: OnDemandBudgetMode.SHARED,
        });

        render(<PrimaryNavigationQuotaExceeded organization={paygOrg} />);

        await userEvent.click(
          await screen.findByRole('button', {name: 'Billing Status'})
        );

        expect(
          await screen.findByText('Continuous Profile Hours - Quota Exceeded')
        ).toBeInTheDocument();
        expect(
          screen.getByText(/To increase your profiling quota, contact support/)
        ).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Contact Support'})).toHaveAttribute(
          'href',
          'mailto:support@sentry.io'
        );
        expect(
          screen.queryByRole('button', {name: 'Contact Sales'})
        ).not.toBeInTheDocument();
        expect(
          screen.getByRole('button', {
            name: 'Dismiss alert for the rest of the billing cycle',
          })
        ).toBeInTheDocument();
      });

      it('should keep the standard CTA for flagged orgs with per-category budgets', async () => {
        const paygOrg = setUpProfilingExceeded({
          features: ['profiling-payg-ineligible'],
          budgetMode: OnDemandBudgetMode.PER_CATEGORY,
        });

        render(<PrimaryNavigationQuotaExceeded organization={paygOrg} />);

        await userEvent.click(
          await screen.findByRole('button', {name: 'Billing Status'})
        );

        expect(
          await screen.findByText('Continuous Profile Hour Quota Exceeded')
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('button', {name: 'Contact Support'})
        ).not.toBeInTheDocument();
      });

      it('should keep the standard CTA for orgs without the flag', async () => {
        const paygOrg = setUpProfilingExceeded({
          features: [],
          budgetMode: OnDemandBudgetMode.SHARED,
        });

        render(<PrimaryNavigationQuotaExceeded organization={paygOrg} />);

        await userEvent.click(
          await screen.findByRole('button', {name: 'Billing Status'})
        );

        expect(
          await screen.findByText('Continuous Profile Hour Quota Exceeded')
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('button', {name: 'Contact Support'})
        ).not.toBeInTheDocument();
      });
    });

    it('should render mixed PAYG ineligible and other categories exceeded', async () => {
      const newSub = SubscriptionFixture({organization, plan: 'am3_business'});
      // Add SIZE_ANALYSIS with usageExceeded
      newSub.categories.sizeAnalyses = MetricHistoryFixture({
        category: DataCategory.SIZE_ANALYSIS,
        reserved: 100,
        prepaid: 100,
        usageExceeded: true,
        order: 20,
      });
      // Set errors as exceeded too
      newSub.categories.errors!.usageExceeded = true;
      // Clear other exceeded flags
      for (const key of Object.keys(newSub.categories) as Array<
        keyof typeof newSub.categories
      >) {
        if (key !== 'sizeAnalyses' && key !== 'errors' && newSub.categories[key]) {
          newSub.categories[key].usageExceeded = false;
        }
      }
      SubscriptionStore.set(organization.slug, newSub);
      localStorage.setItem(
        `billing-status-last-shown-categories-${organization.id}`,
        JSON.stringify('errors-sizeAnalyses')
      );
      mockBillingMembers({body: [MemberFixture({id: '1', email: 'owner@example.com'})]});

      render(<PrimaryNavigationQuotaExceeded organization={organization} />);

      await userEvent.click(await screen.findByRole('button', {name: 'Billing Status'}));

      // Should show PAYG ineligible section
      expect(
        await screen.findByText('Size Analysis Builds - Quota Exceeded')
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          /Your organization has used your full quota of size analysis builds this billing period/
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Contact Sales'})).toHaveAttribute(
        'href',
        'mailto:sales@sentry.io'
      );

      // Should also show standard category section
      expect(screen.getByText('Error Quota Exceeded')).toBeInTheDocument();
      expect(
        screen.getByText(
          /You have used up your quota for errors. Monitoring and new data are paused until your quota resets./
        )
      ).toBeInTheDocument();
      expect(
        await screen.findByRole('link', {name: 'owner@example.com'})
      ).toHaveAttribute('href', 'mailto:owner@example.com');
      expect(screen.getByText('Request Additional Quota')).toBeInTheDocument();
    });
  });
});
