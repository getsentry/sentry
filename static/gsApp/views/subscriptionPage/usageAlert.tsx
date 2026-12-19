import {Fragment, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconFire} from '@sentry/icons/fire';
import {IconStats} from '@sentry/icons/stats';

import {LinkButton} from '@sentry/scraps/button';
import {Container, Stack, Grid} from '@sentry/scraps/layout';

import {t, tct} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TextBlock} from 'sentry/views/settings/components/text/textBlock';

import {AddEventsCTA} from 'getsentry/components/addEventsCTA';
import {RESERVED_BUDGET_QUOTA} from 'getsentry/constants';
import {OrgStatsBanner} from 'getsentry/overrides/orgStatsBanner';
import type {CustomerUsage, Subscription} from 'getsentry/types';
import {
  convertUsageToReservedUnit,
  formatReservedWithUnits,
  getBestActionToIncreaseEventLimits,
  hasPerformance,
  isBizPlanFamily,
  isTokenBilledSeer,
  isUnlimitedReserved,
  UsageAction,
} from 'getsentry/utils/billing';
import {
  getCategoryInfoFromPlural,
  getPlanCategoryName,
  sortCategoriesWithKeys,
} from 'getsentry/utils/dataCategory';
import {isProfilingPaygIneligible} from 'getsentry/utils/profiling';

import {ButtonWrapper, SubscriptionBody} from './styles';

type ProjectedOverages = string[];

type Props = {subscription: Subscription; usage: CustomerUsage};

type ExceededInfoProps = {
  actionSentence: ReactNode;
  primaryCTA: ReactNode;
  subscription: Subscription;
};

function ExceededInfo({actionSentence, primaryCTA, subscription}: ExceededInfoProps) {
  const exceededList = sortCategoriesWithKeys(subscription.categories)
    .filter(
      ([category, metricHistory]) =>
        !isTokenBilledSeer(metricHistory) &&
        (category !== DataCategory.SPANS_INDEXED || subscription.hadCustomDynamicSampling)
    )
    .reduce<string[]>((acc, [category, currentHistory]) => {
      if (currentHistory.usageExceeded) {
        acc.push(
          getPlanCategoryName({
            plan: subscription.planDetails,
            category: category as DataCategory,
            capitalize: false,
            hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
          })
        );
      }
      return acc;
    }, []);

  const quotasExceeded =
    exceededList.length > 0
      ? oxfordizeArray(exceededList)
      : getPlanCategoryName({
          plan: subscription.planDetails,
          category: DataCategory.ERRORS,
          capitalize: false,
          hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
        });

  return (
    <Container
      background="primary"
      borderColor="primary"
      radius="md"
      data-test-id="usage-exceeded-alert"
    >
      <SubscriptionBody>
        <Grid gap="md" columns="max-content auto">
          <IconFire size="md" variant="danger" />
          <div>
            <h3>{t('Usage Exceeded')}</h3>
            <Description>
              {tct(
                'Your organization has depleted its [quotasExceeded] capacity for the current usage period.',
                {quotasExceeded}
              )}{' '}
              {actionSentence}
            </Description>
          </div>
        </Grid>
        {primaryCTA}
      </SubscriptionBody>
    </Container>
  );
}

function PrimaryCTA({
  alertType,
  organization,
  subscription,
}: {
  alertType: string;
  organization: NonNullable<ReturnType<typeof useOrganization>>;
  subscription: Subscription;
}) {
  if (!subscription.canSelfServe) {
    return null;
  }

  return (
    <ButtonWrapper gap="0">
      <AddEventsCTA
        {...{
          organization,
          subscription,
          source: `subscription-usage-alert-${alertType}`,
          referrer: `subscription-usage-alert-${alertType}`,
          buttonProps: {size: 'sm'},
        }}
      />
    </ButtonWrapper>
  );
}

export function UsageAlert({subscription, usage}: Props) {
  const organization = useOrganization();

  function getActionSentence() {
    switch (getBestActionToIncreaseEventLimits(organization, subscription)) {
      case UsageAction.START_TRIAL:
        return t('Start a free trial to avoid data loss.');
      case UsageAction.ADD_EVENTS:
        return t('Increase your event limits to avoid data loss.');
      case UsageAction.REQUEST_ADD_EVENTS:
        return t(
          'Bug your organization owner to increase your event limits to avoid data loss.'
        );
      case UsageAction.REQUEST_UPGRADE:
        return t('Bug your organization owner to upgrade your plan to avoid data loss.');
      case UsageAction.SEND_TO_CHECKOUT:
      default:
        return t('Upgrade your plan to avoid data loss.');
    }
  }

  function formatProjected(projected: number, category: DataCategory): string {
    const displayName = getPlanCategoryName({
      plan: subscription.planDetails,
      category,
      capitalize: false,
      hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
    });

    const categoryInfo = getCategoryInfoFromPlural(category);
    const isAbbreviated = categoryInfo?.formatting.projectedAbbreviated ?? true;

    const formattedAmount = formatReservedWithUnits(projected, category, {isAbbreviated});

    return isAbbreviated
      ? `${formattedAmount} ${displayName}`
      : `${formattedAmount} of ${displayName}`;
  }

  function projectedCategoryOverages() {
    // hide projected overages for plans with on-demand/PAYG for now since
    // shared on-demand/PAYG budget can be applied to any data category
    if (subscription.onDemandMaxSpend) {
      return [];
    }

    return Object.entries(subscription.categories).reduce<ProjectedOverages>(
      (acc, [category, currentHistory]) => {
        if (
          isTokenBilledSeer(currentHistory) ||
          currentHistory.reserved === RESERVED_BUDGET_QUOTA ||
          isUnlimitedReserved(currentHistory.reserved) ||
          isUnlimitedReserved(currentHistory.prepaid)
        ) {
          return acc;
        }
        const projected = usage.totals[category]?.projected || 0;
        const projectedWithReservedUnit = convertUsageToReservedUnit(projected, category);

        const hasOverage =
          !!currentHistory.reserved &&
          projectedWithReservedUnit > (currentHistory.prepaid ?? 0);

        if (hasOverage) {
          acc.push(formatProjected(projectedWithReservedUnit, category as DataCategory));
        }
        return acc;
      },
      []
    );
  }

  function getProjectedOverages(): ProjectedOverages {
    if (subscription.isEnterpriseTrial) {
      return [];
    }
    return projectedCategoryOverages();
  }

  if (!subscription || !usage) {
    return null;
  }

  // These alerts ask for more reserved volume to avoid data loss. Seer credits
  // don't fit that: Seer pauses when they run out, and the Seer wallet card
  // offers auto-reload instead.
  const exceededCategories = Object.entries(subscription.categories)
    .filter(
      ([, metricHistory]) =>
        metricHistory.usageExceeded && !isTokenBilledSeer(metricHistory)
    )
    .map(([category]) => category as DataCategory);
  const hasExceeded = exceededCategories.length > 0;
  // A bigger budget doesn't unblock profiling for these organizations, so they
  // contact support instead.
  const supportCategories = exceededCategories.filter(category =>
    isProfilingPaygIneligible(organization, subscription, category)
  );
  const onlySupportCategoriesExceeded =
    supportCategories.length > 0 &&
    supportCategories.length === exceededCategories.length;
  const supportSentence =
    supportCategories.length > 0
      ? tct(
          'To increase your profiling quota, contact us at [mailto:support@sentry.io].',
          {mailto: <a href="mailto:support@sentry.io" />}
        )
      : null;
  const projectedOverages = getProjectedOverages();
  const hasOverage = hasExceeded || !!projectedOverages.length;

  // if no overage, we can still have a CTA
  if (!hasOverage) {
    return getBestActionToIncreaseEventLimits(organization, subscription) ===
      'request_add_events' &&
      isBizPlanFamily(subscription.planDetails) &&
      hasPerformance(subscription.planDetails) ? (
      <OrgStatsBanner
        organization={organization}
        referrer="subscription-default-event-cta"
      />
    ) : null;
  }

  const showProjected = !hasExceeded;
  const projectedInfo = (
    <Container
      background="primary"
      borderColor="primary"
      radius="md"
      data-test-id="projected-overage-alert"
    >
      <SubscriptionBody>
        <Grid gap="md" columns="max-content auto">
          <IconStats size="md" variant="accent" />
          <div>
            <h3>{t('Projected Overage')}</h3>
            <Description>
              {tct(
                'Based on your previous usage, we predict your organization will need at least [totals].',
                {totals: oxfordizeArray(projectedOverages)}
              )}{' '}
              {getActionSentence()}
            </Description>
          </div>
        </Grid>
        <PrimaryCTA
          alertType="projected-overage"
          organization={organization}
          subscription={subscription}
        />
      </SubscriptionBody>
    </Container>
  );

  return (
    <Stack gap="xl" data-test-id="usage-alert">
      {hasExceeded && (
        <ExceededInfo
          actionSentence={
            onlySupportCategoriesExceeded ? (
              supportSentence
            ) : (
              <Fragment>
                {getActionSentence()}
                {supportSentence && <Fragment> {supportSentence}</Fragment>}
              </Fragment>
            )
          }
          primaryCTA={
            onlySupportCategoriesExceeded ? (
              <ButtonWrapper gap="0">
                <LinkButton href="mailto:support@sentry.io" external size="sm">
                  {t('Contact Support')}
                </LinkButton>
              </ButtonWrapper>
            ) : (
              <PrimaryCTA
                alertType="exceded-quota"
                organization={organization}
                subscription={subscription}
              />
            )
          }
          subscription={subscription}
        />
      )}
      {showProjected && projectedInfo}
    </Stack>
  );
}

const Description = styled(TextBlock)`
  font-size: ${p => p.theme.font.size.md};
  color: ${p => p.theme.tokens.content.secondary};
  margin-bottom: 0;
`;
