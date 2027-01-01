import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {DataCategory} from 'sentry/types/core';
import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  makeEAPError,
  makeEAPTrace,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import {ErrorsOnlyWarnings} from './errorsOnlyWarnings';

describe('ErrorsOnlyWarnings', () => {
  const organization = OrganizationFixture();
  const budget = {enabled: true, budgetMode: 'shared', sharedMaxBudget: 100_00} as any;
  const noBudget = {...budget, enabled: false, sharedMaxBudget: 0};
  const topTier = SubscriptionFixture({
    organization,
    plan: 'am3_team',
  }).planDetails.planCategories.spans!.at(-1)!.events;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', firstTransactionEvent: true}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/stats_v2/`,
      body: {
        groups: [{by: {reason: 'span_usage_exceeded'}, totals: {'sum(quantity)': 10}}],
      },
    });
  });

  it.each([
    {
      name: 'a plan with a budget',
      params: {plan: 'am3_team', onDemandBudgets: budget},
      title: 'pay-as-you-go',
      button: 'Increase Budget',
      advice: 'increase your budget',
    },
    {
      name: 'a plan with larger span volumes',
      params: {plan: 'am3_team', onDemandBudgets: noBudget},
      button: 'Increase Volumes',
      advice: 'increase your quota',
    },
    {
      name: 'a plan at its largest span volume',
      params: {plan: 'am3_team', onDemandBudgets: noBudget},
      reserved: topTier,
      button: 'Set Budget',
      advice: 'set up your pay-as-you-go budget',
    },
    {
      name: 'a plan with a budget for another category only',
      params: {
        plan: 'am3_team',
        onDemandBudgets: {
          enabled: true,
          budgetMode: 'per_category',
          budgets: {errors: 100_00},
        } as any,
      },
      reserved: topTier,
      button: 'Set Budget',
      advice: 'set up your pay-as-you-go budget',
    },
    {
      name: 'a plan with a budget for spans',
      params: {
        plan: 'am3_team',
        onDemandBudgets: {
          enabled: true,
          budgetMode: 'per_category',
          budgets: {spans: 100_00},
        } as any,
      },
      title: 'pay-as-you-go',
      button: 'Increase Budget',
      advice: 'increase your budget',
    },
    {
      name: 'a plan that sells no pay-as-you-go for spans',
      params: {plan: 'am3_team', onDemandBudgets: budget},
      onDemandCategories: [DataCategory.ERRORS],
      reserved: topTier,
      button: 'Upgrade Plan',
      advice: 'upgrade your plan',
    },
    {
      name: 'a subscription that cannot use pay-as-you-go',
      params: {plan: 'am3_team', onDemandBudgets: noBudget, supportsOnDemand: false},
      reserved: topTier,
      button: 'Upgrade Plan',
      advice: 'upgrade your plan',
    },
    {
      name: 'a Developer plan',
      params: {plan: 'am3_f', onDemandBudgets: noBudget, supportsOnDemand: false},
      button: 'Upgrade Plan',
      advice: 'upgrade your plan',
    },
    {
      name: 'a managed plan',
      params: {plan: 'am3_team', onDemandBudgets: noBudget, canSelfServe: false},
      reserved: topTier,
      button: 'Increase Volumes',
      advice: 'increase your quota',
    },
  ])(
    'suggests "$button" for $name',
    async ({params, title, onDemandCategories, reserved, button, advice}) => {
      const subscription = SubscriptionFixture({organization, ...params});
      subscription.categories.spans!.usageExceeded = true;
      if (onDemandCategories) {
        subscription.planDetails.onDemandCategories = onDemandCategories;
      }
      if (reserved) {
        subscription.categories.spans!.reserved = reserved;
      }
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        body: subscription,
      });

      render(
        <ErrorsOnlyWarnings
          organization={organization}
          traceSlug="trace-id"
          tree={TraceTree.FromTrace(makeEAPTrace([makeEAPError()]), {
            replay: null,
            organization,
          })}
        />,
        {organization}
      );

      expect(await screen.findByRole('button', {name: button})).toBeInTheDocument();
      expect(screen.getByText(new RegExp(`${advice}\\.$`))).toBeInTheDocument();
      expect(
        screen.getByText(`You've exceeded your ${title ?? 'quota'}`)
      ).toBeInTheDocument();
    }
  );
});
