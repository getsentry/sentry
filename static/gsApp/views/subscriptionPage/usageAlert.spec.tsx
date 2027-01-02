import {OrganizationFixture} from 'sentry-fixture/organization';

import {CustomerUsageFixture} from 'getsentry-test/fixtures/customerUsage';
import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {PlanDetailsLookupFixture} from 'getsentry-test/fixtures/planDetailsLookup';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {UsageTotalFixture} from 'getsentry-test/fixtures/usageTotal';
import {render, screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {DataCategory} from 'sentry/types/core';

import {GIGABYTE, MILLISECONDS_IN_HOUR} from 'getsentry/constants';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {LineItemTag, OnDemandBudgetMode, type Subscription} from 'getsentry/types';
import {UsageAlert} from 'getsentry/views/subscriptionPage/usageAlert';

describe('Subscription > UsageAlert', () => {
  const emptyUsage = CustomerUsageFixture();

  it('does not render without overage', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({organization, canTrial: false});

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {});

    expect(screen.queryByTestId('usage-alert')).not.toBeInTheDocument();
  });

  it('renders request add events CTA if business, non-billing member, and usage exceeded', () => {
    const organization = OrganizationFixture({access: []});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_business',
      canSelfServe: true,
      categories: {errors: MetricHistoryFixture({usageExceeded: true})},
    });

    SubscriptionStore.set(organization.slug, subscription);
    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByLabelText('Request Additional Quota')).toBeInTheDocument();
  });

  it('renders am1_f usage exceeded errors with trial', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_f',
      categories: {errors: MetricHistoryFixture({usageExceeded: true})},
      canTrial: true,
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/errors capacity/))
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Start Trial')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  it('renders am1 usage exceeded errors and transactions request add events', () => {
    const organization = OrganizationFixture({access: []});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_team',
      categories: {
        errors: MetricHistoryFixture({
          category: DataCategory.ERRORS,
          usageExceeded: true,
        }),
        transactions: MetricHistoryFixture({
          usageExceeded: true,
          category: DataCategory.TRANSACTIONS,
        }),
      },
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/errors and transactions capacity/))
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Request Additional Quota')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  it('renders am2 usage exceeded errors and transactions request add events', () => {
    const organization = OrganizationFixture({access: []});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am2_team',
      categories: {
        errors: MetricHistoryFixture({
          usageExceeded: true,
          category: DataCategory.ERRORS,
        }),
        transactions: MetricHistoryFixture({
          usageExceeded: true,
          category: DataCategory.ATTACHMENTS,
        }),
      },
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/errors and performance units capacity/))
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Request Additional Quota')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  it('renders am1 usage exceeded errors and attachments add events', () => {
    const organization = OrganizationFixture({access: ['org:billing']});
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am1_team',
      categories: {
        errors: MetricHistoryFixture({
          usageExceeded: true,
          category: DataCategory.ERRORS,
        }),
        transactions: MetricHistoryFixture({
          usageExceeded: false,
          category: DataCategory.TRANSACTIONS,
        }),
        attachments: MetricHistoryFixture({
          usageExceeded: true,
          category: DataCategory.ATTACHMENTS,
        }),
      },
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/errors and attachments capacity/))
    ).toBeInTheDocument();
    expect(screen.getByText('Setup On-Demand')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  it('renders am1 all data categories exceeded request upgrade', () => {
    const organization = OrganizationFixture({access: []});
    const plan_id = 'am1_f';
    const planDetails = PlanDetailsLookupFixture(plan_id);
    const subCategories: Subscription['categories'] = {};

    planDetails.categories.forEach(category => {
      subCategories[category] = MetricHistoryFixture({usageExceeded: true, category});
    });

    const subscription = SubscriptionFixture({
      organization,
      plan: plan_id,
      categories: subCategories,
      canTrial: false,
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /errors, transactions, replays, cron monitors, and attachments capacity/
        )
      )
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Request Upgrade')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  it('renders am2 all data categories exceeded request upgrade', () => {
    const organization = OrganizationFixture({access: []});
    const plan_id = 'am2_f';
    const planDetails = PlanDetailsLookupFixture(plan_id);
    const subCategories: Subscription['categories'] = {};

    planDetails.categories.forEach(category => {
      subCategories[category] = MetricHistoryFixture({usageExceeded: true, category});
    });

    const subscription = SubscriptionFixture({
      organization,
      plan: plan_id,
      categories: subCategories,
      canTrial: false,
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /errors, performance units, replays, cron monitors, and attachments capacity/
        )
      )
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Request Upgrade')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  it('renders am3 all data categories exceeded request upgrade', () => {
    const organization = OrganizationFixture({access: []});
    const plan_id = 'am3_f';
    const planDetails = PlanDetailsLookupFixture(plan_id);
    const subCategories: Subscription['categories'] = {};

    planDetails.categories.forEach(category => {
      subCategories[category] = MetricHistoryFixture({usageExceeded: true, category});
    });

    const subscription = SubscriptionFixture({
      organization,
      plan: plan_id,
      categories: subCategories,
      canTrial: false,
    });

    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {organization});

    expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
    expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /errors, replays, spans, cron monitors, and attachments capacity/
        )
      )
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Request Upgrade')).toBeInTheDocument();
    expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
  });

  describe('profiling outside the shared PAYG budget', () => {
    function renderProfilingExceeded({errorsExceeded}: {errorsExceeded: boolean}) {
      const organization = OrganizationFixture({
        access: ['org:billing'],
        features: ['profiling-payg-ineligible'],
      });
      const subscription = SubscriptionFixture({
        organization,
        plan: 'am3_business',
        canSelfServe: true,
        onDemandMaxSpend: 10_000,
        onDemandBudgets: {
          budgetMode: OnDemandBudgetMode.SHARED,
          sharedMaxBudget: 10_000,
          onDemandSpendUsed: 0,
          enabled: true,
        },
        categories: {
          errors: MetricHistoryFixture({usageExceeded: errorsExceeded}),
          profileDuration: MetricHistoryFixture({
            category: DataCategory.PROFILE_DURATION,
            usageExceeded: true,
          }),
        },
      });
      SubscriptionStore.set(organization.slug, subscription);
      render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {
        organization,
      });
    }

    it('tells the org to contact support when only profiling is exceeded', () => {
      renderProfilingExceeded({errorsExceeded: false});

      expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
      expect(
        screen.getByText(textWithMarkupMatcher(/contact us at support@sentry.io/))
      ).toBeInTheDocument();
      expect(screen.queryByText(/Increase your event limits/)).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Contact Support'})).toHaveAttribute(
        'href',
        'mailto:support@sentry.io'
      );
    });

    it('keeps the standard CTA when other categories are also exceeded', () => {
      renderProfilingExceeded({errorsExceeded: true});

      expect(
        screen.getByText(
          textWithMarkupMatcher(/to avoid data loss\. To increase your profiling quota/)
        )
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Contact Support'})
      ).not.toBeInTheDocument();
    });
  });

  describe('self-serve', () => {
    it('does not render upgrade buttons if cannot self-serve', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            canSelfServe: false,
            categories: {
              errors: MetricHistoryFixture({usageExceeded: true}),
              transactions: MetricHistoryFixture({category: DataCategory.TRANSACTIONS}),
              attachments: MetricHistoryFixture({category: DataCategory.ATTACHMENTS}),
            },
          }}
          usage={emptyUsage}
        />,
        {organization}
      );

      expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
      expect(screen.queryByLabelText('Upgrade Plan')).not.toBeInTheDocument();
    });
  });

  describe('projected overage', () => {
    it('renders am1 usage exceeded errors with projected overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am1_f',
            categories: {
              errors: MetricHistoryFixture({
                usageExceeded: true,
                prepaid: 5_000,
                reserved: 5_000,
              }),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {errors: UsageTotalFixture({accepted: 3_000, projected: 7_000})},
          })}
        />,
        {organization}
      );

      expect(screen.getByTestId('usage-exceeded-alert')).toBeInTheDocument();
      expect(screen.getByText('Usage Exceeded')).toBeInTheDocument();
      expect(
        screen.getByText(textWithMarkupMatcher(/errors capacity/))
      ).toBeInTheDocument();

      expect(screen.getByLabelText('Upgrade Plan')).toBeInTheDocument();
      expect(screen.queryByTestId('projected-overage-alert')).not.toBeInTheDocument();
    });

    it('renders am1 with projected errors overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am1_f',
            categories: {errors: MetricHistoryFixture({prepaid: 5_000, reserved: 5_000})},
          }}
          usage={CustomerUsageFixture({
            totals: {errors: UsageTotalFixture({accepted: 3_000, projected: 10_000})},
          })}
        />,
        {organization}
      );

      expect(screen.getByTestId('projected-overage-alert')).toBeInTheDocument();
      expect(screen.getByText('Projected Overage')).toBeInTheDocument();
      expect(screen.getByText(/will need at least 10K errors/)).toBeInTheDocument();
      expect(screen.getByLabelText('Upgrade Plan')).toBeInTheDocument();

      expect(screen.queryByTestId('usage-exceeded-alert')).not.toBeInTheDocument();
    });

    it('does not render without projected errors overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am1_f',
            categories: {
              errors: MetricHistoryFixture({prepaid: 100_000, reserved: 100_000}),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {errors: UsageTotalFixture({accepted: 3_000, projected: 7_000})},
          })}
        />,
        {organization}
      );

      expect(screen.queryByTestId('usage-alert')).not.toBeInTheDocument();
    });

    it('renders am1 with projected errors and transactions overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            categories: {
              errors: MetricHistoryFixture({
                prepaid: 5_000,
                reserved: 5_000,
                category: DataCategory.ERRORS,
              }),
              transactions: MetricHistoryFixture({
                category: DataCategory.TRANSACTIONS,
                prepaid: 10_000,
                reserved: 10_000,
              }),
              attachments: MetricHistoryFixture({category: DataCategory.ATTACHMENTS}),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {
              errors: UsageTotalFixture({accepted: 1_000, projected: 10_000}),
              transactions: UsageTotalFixture({accepted: 3_000, projected: 20_000}),
            },
          })}
        />,
        {organization}
      );

      expect(screen.getByTestId('projected-overage-alert')).toBeInTheDocument();
      expect(screen.getByText('Projected Overage')).toBeInTheDocument();
      expect(
        screen.getByText(/will need at least 10K errors and 20K transactions/)
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Upgrade Plan')).toBeInTheDocument();

      expect(screen.queryByTestId('usage-exceeded-alert')).not.toBeInTheDocument();
    });

    it('renders am2 with projected errors and transactions overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({
        plan: 'am2_f',
        organization,
        canTrial: false,
      });

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            categories: {
              errors: MetricHistoryFixture({
                prepaid: 5_000,
                reserved: 5_000,
                category: DataCategory.ERRORS,
              }),
              transactions: MetricHistoryFixture({
                category: DataCategory.TRANSACTIONS,
                prepaid: 10_000,
                reserved: 10_000,
              }),
              attachments: MetricHistoryFixture({category: DataCategory.ATTACHMENTS}),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {
              errors: UsageTotalFixture({accepted: 1_000, projected: 10_000}),
              transactions: UsageTotalFixture({accepted: 3_000, projected: 20_000}),
            },
          })}
        />,
        {organization}
      );

      expect(screen.getByTestId('projected-overage-alert')).toBeInTheDocument();
      expect(screen.getByText('Projected Overage')).toBeInTheDocument();
      expect(
        screen.getByText(/will need at least 10K errors and 20K performance units/)
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Upgrade Plan')).toBeInTheDocument();

      expect(screen.queryByTestId('usage-exceeded-alert')).not.toBeInTheDocument();
    });

    it('renders am1 with projected attachments overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am1_f',
            categories: {attachments: MetricHistoryFixture({prepaid: 1, reserved: 1})},
          }}
          usage={CustomerUsageFixture({
            totals: {
              attachments: UsageTotalFixture({
                accepted: GIGABYTE * 0.5,
                projected: GIGABYTE * 5,
              }),
            },
          })}
        />,
        {organization}
      );

      expect(screen.getByTestId('projected-overage-alert')).toBeInTheDocument();
      expect(screen.getByText('Projected Overage')).toBeInTheDocument();
      expect(
        screen.getByText(/will need at least 5 GB of attachments/)
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Upgrade Plan')).toBeInTheDocument();

      expect(screen.queryByTestId('usage-exceeded-alert')).not.toBeInTheDocument();
    });

    it('does not render without projected attachments overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am1_f',
            categories: {attachments: MetricHistoryFixture({prepaid: 5, reserved: 5})},
          }}
          usage={CustomerUsageFixture({
            totals: {
              attachments: UsageTotalFixture({
                accepted: GIGABYTE * 40,
                projected: GIGABYTE * 4,
              }),
            },
          })}
        />,
        {organization}
      );

      expect(screen.queryByTestId('usage-alert')).not.toBeInTheDocument();
    });

    it('does not render when an unlimited trial grant makes prepaid unlimited', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am3_team',
            categories: {
              logBytes: MetricHistoryFixture({
                category: DataCategory.LOG_BYTE,
                prepaid: -1,
                reserved: 5,
                free: -1,
              }),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {logBytes: UsageTotalFixture({accepted: 0, projected: 0})},
          })}
        />,
        {organization}
      );

      expect(screen.queryByTestId('usage-alert')).not.toBeInTheDocument();
    });

    it('renders am3 with projected profile duration overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am3_f',
            categories: {
              [DataCategory.PROFILE_DURATION]: MetricHistoryFixture({
                prepaid: 100,
                reserved: 100,
                category: DataCategory.PROFILE_DURATION,
              }),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {
              [DataCategory.PROFILE_DURATION]: UsageTotalFixture({
                accepted: 50 * MILLISECONDS_IN_HOUR,
                projected: 200 * MILLISECONDS_IN_HOUR,
              }),
            },
          })}
        />,
        {organization}
      );

      expect(screen.getByTestId('projected-overage-alert')).toBeInTheDocument();
      expect(screen.getByText('Projected Overage')).toBeInTheDocument();
      expect(screen.getByText(/will need at least 200/)).toBeInTheDocument();
      expect(screen.getByLabelText('Upgrade Plan')).toBeInTheDocument();

      expect(screen.queryByTestId('usage-exceeded-alert')).not.toBeInTheDocument();
    });

    it('does not render without projected profile duration overage', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({organization, canTrial: false});

      render(
        <UsageAlert
          subscription={{
            ...subscription,
            plan: 'am3_f',
            categories: {
              [DataCategory.PROFILE_DURATION]: MetricHistoryFixture({
                prepaid: 500,
                reserved: 500,
                category: DataCategory.PROFILE_DURATION,
              }),
            },
          }}
          usage={CustomerUsageFixture({
            totals: {
              [DataCategory.PROFILE_DURATION]: UsageTotalFixture({
                accepted: 50 * MILLISECONDS_IN_HOUR,
                projected: 200 * MILLISECONDS_IN_HOUR,
              }),
            },
          })}
        />,
        {organization}
      );

      expect(screen.queryByTestId('usage-alert')).not.toBeInTheDocument();
    });
  });

  describe('token-billed Seer credits', () => {
    const seerCreditsUid = '8ee96181-c10a-4fe1-8e00-08af59522463' as DataCategory;
    const seerCredits = MetricHistoryFixture({
      category: seerCreditsUid,
      reserved: 500,
      prepaid: 500,
      usage: 600,
      usageExceeded: true,
      tags: [LineItemTag.GEN_AI_USAGE],
    });

    it('does not render when only Seer credits run over', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({
        organization,
        canTrial: false,
        categories: {[seerCreditsUid]: seerCredits},
      });

      render(
        <UsageAlert
          subscription={subscription}
          usage={CustomerUsageFixture({
            totals: {
              [seerCreditsUid]: UsageTotalFixture({accepted: 600, projected: 600}),
            },
          })}
        />,
        {organization}
      );

      expect(screen.queryByTestId('usage-alert')).not.toBeInTheDocument();
    });

    it('leaves Seer credits out of the usage exceeded alert', () => {
      const organization = OrganizationFixture({access: ['org:billing']});
      const subscription = SubscriptionFixture({
        organization,
        canTrial: false,
        categories: {
          errors: MetricHistoryFixture({usageExceeded: true}),
          [seerCreditsUid]: seerCredits,
        },
      });

      render(<UsageAlert subscription={subscription} usage={emptyUsage} />, {
        organization,
      });

      expect(
        screen.getByText(textWithMarkupMatcher(/depleted its errors capacity/))
      ).toBeInTheDocument();
    });
  });
});
