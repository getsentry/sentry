import {useEffect, useMemo} from 'react';

import emptyTraceImg from 'sentry-images/spot/performance-empty-trace.svg';

import {withPerformanceOnboarding} from 'sentry/data/platformCategories';
import {t, tct} from 'sentry/locale';
import {
  OnboardingDrawerKey,
  OnboardingDrawerStore,
} from 'sentry/stores/onboardingDrawerStore';
import {DataCategoryExact} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useProjects} from 'sentry/utils/useProjects';
import {traceAnalytics} from 'sentry/views/performance/traceDetails/traceAnalytics';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {TraceShape} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {getPricingDocsLinkForEventType} from 'sentry/views/settings/account/notifications/utils';

import {TraceWarningComponents} from './styles';
import {
  usePerformanceSubscriptionDetails,
  type Subscription,
} from './usePerformanceSubscriptionDetails';
import {usePerformanceUsageStats} from './usePerformanceUsageStats';

type ErrorOnlyWarningsProps = {
  organization: Organization;
  traceSlug: string | undefined;
  tree: TraceTree;
};

function filterProjects(projects: Project[], tree: TraceTree) {
  const projectsWithNoPerformance: Project[] = [];
  const projectsWithOnboardingChecklist: Project[] = [];

  for (const project of projects) {
    const hasProject = tree.projects.has(Number(project.id));
    if (hasProject) {
      if (!project.firstTransactionEvent) {
        projectsWithNoPerformance.push(project);
        if (project.platform && withPerformanceOnboarding.has(project.platform)) {
          projectsWithOnboardingChecklist.push(project);
        }
      }
    }
  }

  return {projectsWithNoPerformance, projectsWithOnboardingChecklist};
}

type PerformanceSetupBannerProps = {
  projectsWithNoPerformance: Project[];
  projectsWithOnboardingChecklist: Project[];
} & ErrorOnlyWarningsProps;

function PerformanceSetupBanner({
  traceSlug,
  organization,
  projectsWithNoPerformance,
  projectsWithOnboardingChecklist,
}: PerformanceSetupBannerProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const LOCAL_STORAGE_KEY = `${traceSlug}:performance-orphan-error-onboarding-banner-hide`;
  const hideBanner =
    projectsWithNoPerformance.length === 0 ||
    projectsWithOnboardingChecklist.length === 0;

  useEffect(() => {
    if (hideBanner) {
      return;
    }

    traceAnalytics.trackPerformanceSetupBannerLoaded(organization);

    if (location.hash === '#performance-sidequest') {
      OnboardingDrawerStore.open(OnboardingDrawerKey.PERFORMANCE_ONBOARDING);
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [projectsWithOnboardingChecklist, hideBanner, organization, location.hash]);

  if (hideBanner) {
    return null;
  }

  return (
    <TraceWarningComponents.Banner
      title={t('Your setup is incomplete')}
      description={t(
        'Want to know why this string of errors happened? Configure tracing for your SDKs to see correlated events across your services.'
      )}
      image={emptyTraceImg}
      onPrimaryButtonClick={() => {
        traceAnalytics.trackPerformanceSetupChecklistTriggered(organization);
        navigate(
          {
            pathname: location.pathname,
            query: {
              ...location.query,
              project: projectsWithOnboardingChecklist.map(project => project.id),
            },
            hash: '#performance-sidequest',
          },
          {replace: true}
        );
        OnboardingDrawerStore.open(OnboardingDrawerKey.PERFORMANCE_ONBOARDING);
      }}
      onSecondaryButtonClick={() =>
        traceAnalytics.trackPerformanceSetupLearnMoreClicked(organization)
      }
      localStorageKey={LOCAL_STORAGE_KEY}
      docsRoute="https://docs.sentry.io/product/performance/"
      primaryButtonText={t('Set Up Tracing')}
    />
  );
}

/**
 * Advises only what the plan sells. Developer plans, for example, have no larger span
 * volume and no pay-as-you-go budget.
 */
function getQuotaAdvice(subscription: Subscription | undefined) {
  if (subscription && hasBudget(subscription)) {
    return {
      ctaText: t('Increase Budget'),
      description: t(
        'Spans are being dropped. To start seeing traces with spans, increase your budget.'
      ),
    };
  }
  if (!subscription || canIncreaseVolume(subscription)) {
    return {
      ctaText: t('Increase Volumes'),
      description: t(
        'Spans are being dropped. To start seeing traces with spans, increase your quota.'
      ),
    };
  }
  if (
    subscription.planDetails.allowOnDemand &&
    subscription.supportsOnDemand &&
    hasPaygRate(subscription)
  ) {
    return {
      ctaText: t('Set Budget'),
      description: tct(
        'Spans are being dropped. To start seeing traces with spans, set up your [budgetTerm] budget.',
        {budgetTerm: subscription.planDetails.budgetTerm}
      ),
    };
  }
  return {
    ctaText: t('Upgrade Plan'),
    description: t(
      'Spans are being dropped. To start seeing traces with spans, upgrade your plan.'
    ),
  };
}

function getTracingCategory({categories}: Subscription) {
  return 'transactions' in categories ? 'transactions' : 'spans';
}

/**
 * A plan can sell pay-as-you-go for some categories only.
 */
function hasPaygRate(subscription: Subscription) {
  return subscription.planDetails.onDemandCategories.includes(
    getTracingCategory(subscription)
  );
}

function hasBudget(subscription: Subscription) {
  const {onDemandBudgets} = subscription;
  if (!onDemandBudgets?.enabled || !hasPaygRate(subscription)) {
    return false;
  }
  if (onDemandBudgets.budgetMode === 'per_category') {
    return (onDemandBudgets.budgets?.[getTracingCategory(subscription)] ?? 0) > 0;
  }
  return true;
}

function canIncreaseVolume({canSelfServe, categories, planDetails}: Subscription) {
  // An account manager can sell a volume that checkout does not offer.
  if (!canSelfServe) {
    return true;
  }
  const {spans, transactions} = planDetails.planCategories;
  if ('transactions' in categories) {
    return hasLargerTier(transactions, categories.transactions.reserved);
  }
  return 'spans' in categories && hasLargerTier(spans, categories.spans.reserved);
}

function hasLargerTier(tiers: Array<{events: number}> = [], reserved: number | null) {
  return tiers.some(tier => tier.events > (reserved ?? 0));
}

function PerformanceQuotaExceededWarning(props: ErrorOnlyWarningsProps) {
  const navigate = useNavigate();
  const {data: performanceUsageStats} = usePerformanceUsageStats({
    organization: props.organization,
    tree: props.tree,
  });

  const {
    data: {hasExceededPerformanceUsageLimit, subscription},
  } = usePerformanceSubscriptionDetails({traceItemDataset: 'default'});

  // Check if events were dropped due to exceeding the transaction quota, around when the trace occurred.
  const droppedTransactionsCount = performanceUsageStats?.totals['sum(quantity)'] || 0;

  const hideBanner = droppedTransactionsCount === 0 || !hasExceededPerformanceUsageLimit;

  useEffect(() => {
    if (hideBanner) {
      return;
    }

    traceAnalytics.trackQuotaExceededBannerLoaded(props.organization, props.tree.shape);
  }, [hideBanner, props.organization, props.tree.shape]);

  if (hideBanner) {
    return null;
  }

  const title = tct("You've exceeded your [billingType]", {
    billingType:
      subscription && hasBudget(subscription)
        ? subscription.planDetails.budgetTerm
        : t('quota'),
  });

  const {ctaText, description} = getQuotaAdvice(subscription);

  return (
    <TraceWarningComponents.Banner
      localStorageKey={`${props.traceSlug}:transaction-usage-warning-banner-hide`}
      image={emptyTraceImg}
      title={title}
      description={description}
      onSecondaryButtonClick={() => {
        traceAnalytics.trackQuotaExceededLearnMoreClicked(
          props.organization,
          props.tree.shape
        );
      }}
      onPrimaryButtonClick={() => {
        traceAnalytics.trackQuotaExceededIncreaseBudgetClicked(
          props.organization,
          props.tree.shape
        );
        navigate({
          pathname: '/checkout/?referrer=trace-view',
          query: {skipBundles: true},
        });
      }}
      docsRoute={getPricingDocsLinkForEventType(
        subscription?.categories && 'spans' in subscription.categories
          ? DataCategoryExact.SPAN
          : DataCategoryExact.TRANSACTION
      )}
      primaryButtonText={ctaText}
    />
  );
}

export function ErrorsOnlyWarnings({
  traceSlug,
  tree,
  organization,
}: ErrorOnlyWarningsProps) {
  const {projects} = useProjects();

  const {projectsWithNoPerformance, projectsWithOnboardingChecklist} = useMemo(() => {
    return filterProjects(projects, tree);
  }, [projects, tree]);

  if (tree.type !== 'trace' || tree.shape !== TraceShape.ONLY_ERRORS) {
    return null;
  }

  return projectsWithNoPerformance.length > 0 ? (
    <PerformanceSetupBanner
      traceSlug={traceSlug}
      tree={tree}
      organization={organization}
      projectsWithNoPerformance={projectsWithNoPerformance}
      projectsWithOnboardingChecklist={projectsWithOnboardingChecklist}
    />
  ) : (
    <PerformanceQuotaExceededWarning
      traceSlug={traceSlug}
      tree={tree}
      organization={organization}
    />
  );
}
