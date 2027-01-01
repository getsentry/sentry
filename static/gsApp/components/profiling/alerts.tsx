import {useState} from 'react';
import styled from '@emotion/styled';

import {Alert} from '@sentry/scraps/alert';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {getDaysSinceDate} from 'sentry/utils/getDaysSinceDate';
import {getProfileDurationCategoryForPlatform} from 'sentry/utils/profiling/platforms';
import {useOrganization} from 'sentry/utils/useOrganization';

import {AddEventsCTA, type EventType} from 'getsentry/components/addEventsCTA';
import {StartTrialButton} from 'getsentry/components/startTrialButton';
import {UpgradeOrTrialButton} from 'getsentry/components/upgradeOrTrialButton';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {BilledDataCategoryInfo, ProductTrial, Subscription} from 'getsentry/types';
import {displayBudgetName, getProductTrial, UsageAction} from 'getsentry/utils/billing';
import {getCategoryInfoFromPlural} from 'getsentry/utils/dataCategory';
import {BudgetUsage, checkBudgetUsageFor} from 'getsentry/utils/profiling';

export function makeLinkToOwnersAndBillingMembers(
  organization: Organization,
  referrer: string
) {
  return `/settings/${organization.slug}/members/?referrer=${referrer}&query=role%3Abilling+role%3Aowner`;
}

export function makeLinkToManageSubscription(
  organization: Organization,
  referrer: string
) {
  return `/settings/${organization.slug}/billing/overview/?referrer=${referrer}`;
}

interface ContinuousProfilingBillingRequirementBanner {
  project: Project;
}

export function ContinuousProfilingBillingRequirementBanner({
  project,
}: ContinuousProfilingBillingRequirementBanner) {
  const organization = useOrganization();
  const subscription = useSubscription();

  if (!subscription) {
    return null;
  }

  // only check quota for plans with continuous profiling
  if (!subscription.planDetails?.categories?.includes(DataCategory.PROFILE_DURATION)) {
    return null;
  }

  const dataCategory = getProfileDurationCategoryForPlatform(project.platform);

  // We don't know the correct category for the platform,
  // likely doesn't support profiling.
  if (!dataCategory) {
    return null;
  }

  const categoryInfo = getCategoryInfoFromPlural(dataCategory);
  if (!categoryInfo) {
    return null;
  }

  // There's budget allocated so profiling can be used.
  const budgetUsage = checkBudgetUsageFor(subscription, dataCategory);

  if (budgetUsage === BudgetUsage.EXCEEDED) {
    // budget configured but has been consumed
    return null;
  }

  // only true when there is no configured budget
  if (budgetUsage !== BudgetUsage.UNAVAILABLE) {
    return null;
  }

  const budgetOption = getProfilingBudgetOption(subscription, dataCategory);
  if (!budgetOption) {
    return null;
  }

  const action = (
    <ProfilingBudgetAction
      budgetOption={budgetOption}
      dataCategory={dataCategory}
      organization={organization}
      referrer="profiling-onboarding"
      source="profiling_onboarding"
      subscription={subscription}
    />
  );
  switch (budgetOption.type) {
    case 'business-trial':
      return <BusinessTrialBanner action={action} categoryInfo={categoryInfo} />;
    case 'product-trial':
      return <ProductTrialBanner action={action} categoryInfo={categoryInfo} />;
    case 'budget':
      return (
        <OnDemandOrPaygBanner
          action={action}
          categoryInfo={categoryInfo}
          subscription={subscription}
        />
      );
    default:
      return null;
  }
}

type ProfilingBudgetOption =
  | {type: 'business-trial'}
  | {trial: ProductTrial; type: 'product-trial'}
  | {type: 'budget'};

/**
 * How an organization with no profiling budget can start profiling: a Business plan
 * trial, a product trial, or a pay-as-you-go budget. Returns null while a product
 * trial is running.
 */
export function getProfilingBudgetOption(
  subscription: Subscription,
  dataCategory: DataCategory.PROFILE_DURATION | DataCategory.PROFILE_DURATION_UI
): ProfilingBudgetOption | null {
  if (subscription.canTrial) {
    return {type: 'business-trial'};
  }

  const trial = getProductTrial(subscription.productTrials ?? null, dataCategory);

  if (trial) {
    const daysLeft = -1 * getDaysSinceDate(trial.endDate ?? '');
    if (daysLeft >= 0) {
      if (trial.isStarted) {
        return null;
      }
      return {type: 'product-trial', trial};
    }
  }

  return {type: 'budget'};
}

interface ProfilingBudgetActionProps {
  budgetOption: ProfilingBudgetOption;
  dataCategory: DataCategory.PROFILE_DURATION | DataCategory.PROFILE_DURATION_UI;
  organization: Organization;
  referrer: string;
  source: string;
  subscription: Subscription;
}

export function ProfilingBudgetAction({
  budgetOption,
  dataCategory,
  organization,
  referrer,
  source,
  subscription,
}: ProfilingBudgetActionProps) {
  switch (budgetOption.type) {
    case 'business-trial':
      return (
        <UpgradeOrTrialButton
          source={source}
          action="trial"
          subscription={subscription}
          organization={organization}
        />
      );
    case 'product-trial':
      return (
        <StartProductTrialButton
          organization={organization}
          source={source}
          trial={budgetOption.trial}
        />
      );
    case 'budget':
      return (
        <AddEventsCTA
          organization={organization}
          subscription={subscription}
          buttonProps={{variant: 'primary', size: 'sm', style: {textDecoration: 'none'}}}
          eventTypes={[getCategoryInfoFromPlural(dataCategory)?.name as EventType]}
          action={
            organization.access?.includes('org:billing')
              ? UsageAction.ADD_EVENTS
              : UsageAction.REQUEST_ADD_EVENTS
          }
          referrer={referrer}
          source={source}
        />
      );
    default:
      return null;
  }
}

function StartProductTrialButton({
  organization,
  source,
  trial,
}: {
  organization: Organization;
  source: string;
  trial: ProductTrial;
}) {
  const [isStartingTrial, setIsStartingTrial] = useState(false);

  return (
    <StartTrialButton
      size="sm"
      organization={organization}
      source={source}
      requestData={{
        productTrial: {category: trial.category, reasonCode: trial.reasonCode},
      }}
      aria-label={t('Start trial')}
      variant="primary"
      handleClick={() => setIsStartingTrial(true)}
      onTrialStarted={() => setIsStartingTrial(true)}
      onTrialFailed={() => setIsStartingTrial(false)}
      busy={isStartingTrial}
      disabled={isStartingTrial}
    />
  );
}

interface ProductBannerProps {
  action: React.ReactNode;
  categoryInfo: BilledDataCategoryInfo;
}

function BusinessTrialBanner({action, categoryInfo}: ProductBannerProps) {
  return (
    <Alert variant="info">
      <Heading as="h3">{t('Try Sentry Business for Free')}</Heading>
      <AlertBody>
        <Text>
          {tct(
            'Want to give [product] a test drive without paying? Start a Business plan trial, free for 14 days.',
            {product: categoryInfo.productName}
          )}
        </Text>
      </AlertBody>
      <div>{action}</div>
    </Alert>
  );
}

function ProductTrialBanner({action, categoryInfo}: ProductBannerProps) {
  return (
    <Alert variant="info">
      <Heading as="h3">
        {tct('Try [product] for free', {product: categoryInfo.productName})}
      </Heading>
      <AlertBody>
        <Text>
          {tct(
            'Activate your trial to take advantage of 14 days of unlimited [product]',
            {product: categoryInfo.productName}
          )}
        </Text>
      </AlertBody>
      <div>{action}</div>
    </Alert>
  );
}

function OnDemandOrPaygBanner({
  action,
  categoryInfo,
  subscription,
}: ProductBannerProps & {subscription: Subscription}) {
  return (
    <Alert variant="info">
      <Heading as="h3">
        {displayBudgetName(subscription.planDetails, {title: true})}
      </Heading>
      <AlertBody>
        <Text>
          {tct(
            '[product] is charged on a [budgetTerm] basis. Please ensure you have set up a budget.',
            {
              product: categoryInfo.productName,
              budgetTerm: subscription.planDetails.budgetTerm,
            }
          )}
        </Text>
      </AlertBody>
      <div>{action}</div>
    </Alert>
  );
}

const AlertBody = styled('div')`
  margin-bottom: ${p => p.theme.space.md};
`;
