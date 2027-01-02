import type React from 'react';
import {Fragment, useCallback, useEffect, useRef} from 'react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';
import snakeCase from 'lodash/snakeCase';
import moment from 'moment-timezone';

import {Button, LinkButton, type ButtonProps} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';

import type {PromptData} from 'sentry/actionCreators/prompts';
import {usePrompts} from 'sentry/actionCreators/prompts';
import {t, tct} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {getDaysSinceDate} from 'sentry/utils/getDaysSinceDate';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {
  PrimaryNavigation,
  usePrimaryNavigationButtonOverlay,
} from 'sentry/views/navigation/primary/components';

import {AddEventsCTA, type EventType} from 'getsentry/components/addEventsCTA';
import {useBillingMembers} from 'getsentry/hooks/useBillingMembers';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {
  OnDemandBudgetMode,
  type BillingMetricHistory,
  type Subscription,
} from 'getsentry/types';
import {
  displayBudgetName,
  getBestActionToIncreaseEventLimits,
  isTokenBilledSeer,
  UsageAction,
} from 'getsentry/utils/billing';
import {
  getCategoryInfoFromPlural,
  getSingularCategoryName,
  listDisplayNames,
  sortCategoriesWithKeys,
} from 'getsentry/utils/dataCategory';
import {isProfilingPaygIneligible} from 'getsentry/utils/profiling';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

const COMMON_BUTTON_PROPS: Partial<ButtonProps> = {size: 'xs'};

/**
 * Categories that are ineligible for PAYG (pay-as-you-go/on-demand) billing.
 * These require special handling with a "Contact Sales" CTA instead of the
 * standard AddEventsCTA, as customers cannot purchase additional quota
 * through self-serve.
 *
 * Currently includes: SIZE_ANALYSIS, INSTALLABLE_BUILD
 */
const PAYG_INELIGIBLE_CATEGORIES = [
  DataCategory.SIZE_ANALYSIS,
  DataCategory.INSTALLABLE_BUILD,
] as const;

function isPaygIneligibleCategory(category: DataCategory): boolean {
  return PAYG_INELIGIBLE_CATEGORIES.includes(
    category as (typeof PAYG_INELIGIBLE_CATEGORIES)[number]
  );
}

function getPaygIneligibleSubheader(
  paygIneligibleCategories: DataCategory[],
  subscription: Subscription
): React.ReactNode {
  const paygIneligibleCategoryList = listDisplayNames({
    plan: subscription.planDetails,
    categories: paygIneligibleCategories,
    hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
    shouldTitleCase: true,
  });
  return tct('[categories] - Quota Exceeded', {categories: paygIneligibleCategoryList});
}

/**
 * Who a PAYG-ineligible organization contacts for more quota. Sales sells more of
 * the categories that self-serve plans can't buy. Support lifts the profiling block
 * on organizations whose shared budget doesn't cover profiling.
 */
type PaygIneligibleContact = 'sales' | 'support';

function getPaygIneligibleBodyCopy(
  paygIneligibleCategories: DataCategory[],
  subscription: Subscription,
  contact: PaygIneligibleContact
): React.ReactNode {
  const paygIneligibleCategoryList = listDisplayNames({
    plan: subscription.planDetails,
    categories: paygIneligibleCategories,
    hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
  });
  if (contact === 'support') {
    return tct(
      "Your organization has used your full quota of [categories] this billing period. Your [budgetTerm] budget doesn't cover profiling, so new profiling data is paused until your quota resets. To increase your profiling quota, contact support:",
      {
        categories: paygIneligibleCategoryList,
        budgetTerm: displayBudgetName(subscription.planDetails),
      }
    );
  }
  return tct(
    'Your organization has used your full quota of [categories] this billing period. Your quota will reset when the next billing period begins. For an unlimited quota, you can contact sales to discuss custom pricing available on the Enterprise plan:',
    {categories: paygIneligibleCategoryList}
  );
}

function PaygIneligibleSection({
  categories,
  contact,
  subscription,
  children,
}: {
  categories: DataCategory[];
  contact: PaygIneligibleContact;
  subscription: Subscription;
  children?: React.ReactNode;
}) {
  return (
    <Fragment>
      <Title>{getPaygIneligibleSubheader(categories, subscription)}</Title>
      <Description>
        {getPaygIneligibleBodyCopy(categories, subscription, contact)}
      </Description>
      <Flex justify={children ? 'between' : 'start'} align="center">
        <LinkButton
          variant="primary"
          href={
            contact === 'support' ? 'mailto:support@sentry.io' : 'mailto:sales@sentry.io'
          }
          external
          size="xs"
        >
          {contact === 'support' ? t('Contact Support') : t('Contact Sales')}
        </LinkButton>
        {children}
      </Flex>
    </Fragment>
  );
}

const MAX_LISTED_RECIPIENTS = 3;

function QuotaRequestRecipients() {
  const {data: billingMembers = [], isSuccess} = useBillingMembers();

  if (billingMembers.length === 0) {
    // The request is emailed to exactly these members, so a loaded empty list
    // means it would reach nobody.
    return (
      <Description>
        {isSuccess
          ? tct(
              'Your organization has no active Owners or Billing members, so nobody will get this request. Contact us at [mailto:support@sentry.io] for help.',
              {mailto: <a href="mailto:support@sentry.io" />}
            )
          : t(
              "Your organization's Owners and Billing members will get an email asking them to increase your quota."
            )}
      </Description>
    );
  }

  const listedMembers = billingMembers.slice(0, MAX_LISTED_RECIPIENTS);
  const unlistedCount = billingMembers.length - listedMembers.length;

  return (
    <Description>
      {tct(
        "Your organization's Owners and Billing members ([recipients]) will get an email asking them to increase your quota.",
        {
          recipients: (
            <Fragment>
              {listedMembers.map((member, i) => (
                <Fragment key={member.id}>
                  {i > 0 && ', '}
                  <a href={`mailto:${member.email}`}>{member.email}</a>
                </Fragment>
              ))}
              {unlistedCount > 0 && `, ${t('and %s more', unlistedCount)}`}
            </Fragment>
          ),
        }
      )}
    </Description>
  );
}

function QuotaExceededContent({
  exceededCategories,
  subscription,
  organization,
  onClick,
  isDismissed,
}: {
  exceededCategories: DataCategory[];
  isDismissed: boolean;
  onClick: ({
    categories,
    eventTypes,
    isManual,
  }: {
    categories: DataCategory[];
    eventTypes: EventType[];
    isManual?: boolean;
  }) => void;
  organization: Organization;
  subscription: Subscription;
}) {
  // Separate PAYG-ineligible categories from other categories
  const salesCategories = exceededCategories.filter(isPaygIneligibleCategory);
  const supportCategories = exceededCategories.filter(category =>
    isProfilingPaygIneligible(organization, subscription, category)
  );
  const paygIneligibleGroups = (
    [
      {contact: 'sales', categories: salesCategories},
      {contact: 'support', categories: supportCategories},
    ] as const
  ).filter(group => group.categories.length > 0);
  const paygIneligibleCategories = [...salesCategories, ...supportCategories];
  const otherCategories = exceededCategories.filter(
    cat => !paygIneligibleCategories.includes(cat)
  );

  const seatCategories: DataCategory[] = [];
  const usageCategories: DataCategory[] = [];
  const eventTypes: EventType[] = otherCategories.map(category => {
    const categoryInfo = getCategoryInfoFromPlural(category);
    if (categoryInfo?.tallyType === 'seat') {
      seatCategories.push(category);
    } else {
      usageCategories.push(category);
    }
    return (categoryInfo?.name ?? category) as EventType;
  });

  // Get event types for PAYG-ineligible categories (for analytics/dismiss)
  const paygIneligibleEventTypes: EventType[] = paygIneligibleCategories.map(category => {
    const categoryInfo = getCategoryInfoFromPlural(category);
    return (categoryInfo?.name ?? category) as EventType;
  });

  const allEventTypes = [...eventTypes, ...paygIneligibleEventTypes];
  // Passed to AddEventsCTA too, so the recipient line always matches the button.
  const action =
    getBestActionToIncreaseEventLimits(organization, subscription) || undefined;
  const isQuotaRequest = action === UsageAction.REQUEST_ADD_EVENTS;

  const usageCategoryList = listDisplayNames({
    plan: subscription.planDetails,
    categories: usageCategories,
    hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
  });
  const seatCategoryList = listDisplayNames({
    plan: subscription.planDetails,
    categories: seatCategories,
    hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
  });

  // If ONLY PAYG-ineligible categories are exceeded, show Contact Sales or Support content
  if (paygIneligibleCategories.length > 0 && otherCategories.length === 0) {
    return (
      <Container background="primary">
        <Header>
          <HeaderTitle>{t('Billing Status')}</HeaderTitle>
        </Header>
        <Body>
          {paygIneligibleGroups.map((group, index) => (
            <PaygIneligibleSection
              key={group.contact}
              categories={group.categories}
              contact={group.contact}
              subscription={subscription}
            >
              {index === paygIneligibleGroups.length - 1 && !isDismissed && (
                <Button
                  aria-label={t('Dismiss alert for the rest of the billing cycle')}
                  onClick={() =>
                    onClick({
                      eventTypes: paygIneligibleEventTypes,
                      categories: paygIneligibleCategories,
                      isManual: true,
                    })
                  }
                  {...COMMON_BUTTON_PROPS}
                >
                  {t('Dismiss')}
                </Button>
              )}
            </PaygIneligibleSection>
          ))}
        </Body>
      </Container>
    );
  }

  // If BOTH PAYG-ineligible and other categories are exceeded, show both sections
  if (paygIneligibleCategories.length > 0 && otherCategories.length > 0) {
    return (
      <Container background="primary">
        <Header>
          <HeaderTitle>{t('Billing Status')}</HeaderTitle>
        </Header>
        <Body>
          {/* PAYG-ineligible categories sections */}
          {paygIneligibleGroups.map(group => (
            <PaygIneligibleSection
              key={group.contact}
              categories={group.categories}
              contact={group.contact}
              subscription={subscription}
            />
          ))}

          {/* Standard categories section */}
          <Title>
            {otherCategories.length === 1
              ? tct('[category] Quota Exceeded', {
                  category: getSingularCategoryName({
                    plan: subscription.planDetails,
                    category: otherCategories[0]!,
                    hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
                    title: true,
                  }),
                })
              : t('Additional Quotas Exceeded')}
          </Title>
          {usageCategories.length > 0 && (
            <Description>
              {tct(
                'You have used up your quota for [usageCategoryList]. Monitoring and new data [descriptor]are paused until your quota resets.',
                {
                  usageCategoryList,
                  descriptor: usageCategories.length > 1 ? t('for these features ') : '',
                }
              )}
            </Description>
          )}
          {seatCategories.length > 0 && (
            <Description>
              {tct(
                '[prefix] reached your quota for [seatCategoryList]. Existing monitors remain active, but you cannot add new ones until your quota resets.',
                {
                  prefix: usageCategories.length > 0 ? t('You have also') : t('You have'),
                  seatCategoryList,
                }
              )}
            </Description>
          )}
          {isQuotaRequest && <QuotaRequestRecipients />}
          <Flex justify="between" align="center">
            <AddEventsCTA
              action={action}
              organization={organization}
              subscription={subscription}
              buttonProps={COMMON_BUTTON_PROPS}
              eventTypes={eventTypes}
              notificationType="overage_critical"
              referrer={`overage-alert-${eventTypes.join('-')}`}
              source="nav-quota-overage"
              handleRequestSent={() => onClick({eventTypes, categories: otherCategories})}
            />
            {!isDismissed && (
              <Button
                aria-label={t('Dismiss alert for the rest of the billing cycle')}
                onClick={() =>
                  onClick({
                    eventTypes: allEventTypes,
                    categories: exceededCategories,
                    isManual: true,
                  })
                }
                {...COMMON_BUTTON_PROPS}
              >
                {t('Dismiss')}
              </Button>
            )}
          </Flex>
        </Body>
      </Container>
    );
  }

  // Standard content for PAYG-eligible categories only
  return (
    <Container background="primary">
      <Header>
        <HeaderTitle>{t('Billing Status')}</HeaderTitle>
      </Header>
      <Body>
        <Title>
          {exceededCategories.length === 1
            ? tct('[category] Quota Exceeded', {
                category: getSingularCategoryName({
                  plan: subscription.planDetails,
                  category: exceededCategories[0]!,
                  hadCustomDynamicSampling: subscription.hadCustomDynamicSampling,
                  title: true,
                }),
              })
            : t('Quotas Exceeded')}
        </Title>
        {usageCategories.length > 0 && (
          <Description>
            {tct(
              'You have used up your quota for [usageCategoryList]. Monitoring and new data [descriptor]are paused until your quota resets.',
              {
                usageCategoryList,
                descriptor: usageCategories.length > 1 ? t('for these features ') : '',
              }
            )}
          </Description>
        )}
        {seatCategories.length > 0 && (
          <Description>
            {tct(
              '[prefix] reached your quota for [seatCategoryList]. Existing monitors remain active, but you cannot add new ones until your quota resets.',
              {
                prefix: usageCategories.length > 0 ? t('You have also') : t('You have'),
                seatCategoryList,
              }
            )}
          </Description>
        )}
        {isQuotaRequest && <QuotaRequestRecipients />}
        <Flex justify="between" align="center">
          <AddEventsCTA
            action={action}
            organization={organization}
            subscription={subscription}
            buttonProps={COMMON_BUTTON_PROPS}
            eventTypes={eventTypes}
            notificationType="overage_critical"
            referrer={`overage-alert-${eventTypes.join('-')}`}
            source="nav-quota-overage"
            handleRequestSent={() =>
              onClick({eventTypes, categories: exceededCategories})
            }
          />
          {!isDismissed && (
            <Button
              aria-label={t('Dismiss alert for the rest of the billing cycle')}
              onClick={() =>
                onClick({eventTypes, categories: exceededCategories, isManual: true})
              }
              {...COMMON_BUTTON_PROPS}
            >
              {t('Dismiss')}
            </Button>
          )}
        </Flex>
      </Body>
    </Container>
  );
}

export function PrimaryNavigationQuotaExceeded({
  organization,
}: {
  organization: Organization;
}) {
  const subscription = useSubscription();
  const exceededCategories = (
    sortCategoriesWithKeys(subscription?.categories ?? {}) as Array<
      [DataCategory, BillingMetricHistory]
    >
  )
    // The Seer wallet card on the subscription page covers Seer credits: more
    // quota or a plan upgrade doesn't add credits, auto-reload does.
    .filter(
      ([category, metricHistory]) =>
        !isTokenBilledSeer(metricHistory) &&
        (category !== DataCategory.SPANS_INDEXED ||
          subscription?.hadCustomDynamicSampling)
    )
    .reduce<DataCategory[]>((acc, [category, currentHistory]) => {
      if (currentHistory.usageExceeded) {
        const designatedBudget =
          subscription?.onDemandBudgets?.budgetMode === OnDemandBudgetMode.PER_CATEGORY
            ? subscription.onDemandBudgets.budgets[category]
            : subscription?.onDemandMaxSpend;

        const reservedTiers = subscription?.planDetails.planCategories?.[category];
        if (
          !designatedBudget &&
          reservedTiers?.length === 1 &&
          reservedTiers[0]?.events === 1
        ) {
          // if there isn't any PAYG and the category has a single reserved tier which is 1 (ie. crons, uptime, etc),
          // then we don't need to show the alert
          return acc;
        }
        acc.push(category);
      }
      return acc;
    }, []);
  const promptsToCheck = exceededCategories
    .map(category => {
      return `${snakeCase(category)}_overage_alert`;
    })
    .filter(Boolean);

  /**
   * Check if the prompt is snoozed for the current on-demand period.
   * Valid snoozed prompts are those that were snoozed on or after the start of the current on-demand period
   * and before the start of the next on-demand period.
   */
  const isSnoozedForCurrentPeriod = (prompt: PromptData) => {
    const snoozedTime = prompt?.snoozedTime ?? prompt?.dismissedTime;
    if (typeof snoozedTime !== 'number') {
      return false;
    }
    const onDemandPeriodStart = moment(subscription?.onDemandPeriodStart).utc();
    const nextPeriodStart = moment(subscription?.onDemandPeriodEnd).utc().add(1, 'day');
    const snoozedOn = moment.unix(snoozedTime).utc();
    return (
      snoozedOn.isSameOrAfter(onDemandPeriodStart) && snoozedOn.isBefore(nextPeriodStart)
    );
  };

  const {isLoading, isError, isPromptDismissed, snoozePrompt} = usePrompts({
    features: promptsToCheck,
    organization,
    daysToSnooze:
      -1 *
      getDaysSinceDate(subscription?.onDemandPeriodEnd ?? moment().utc().toISOString()),
    isDismissed: isSnoozedForCurrentPeriod,
    options: {enabled: promptsToCheck.length > 0},
  });

  const {
    isOpen,
    triggerProps: overlayTriggerProps,
    overlayProps,
    state: overlayState,
  } = usePrimaryNavigationButtonOverlay({});
  const hasSnoozedAllPrompts = useCallback(() => {
    return Object.values(isPromptDismissed).every(Boolean);
  }, [isPromptDismissed]);

  const [lastShownCategories, setLastShownCategories] = useLocalStorageState<
    string | null
  >(`billing-status-last-shown-categories-${organization.id}`, null);
  const [lastShownDate, setLastShownDate] = useLocalStorageState<string | null>(
    `billing-status-last-shown-date-${organization.id}`,
    null
  );

  const hasAutoOpenedAlertRef = useRef(false);
  useEffect(() => {
    // auto open the alert if it hasn't been explicitly dismissed, and
    // either it has been more than a day since the last shown date,
    // the categories have changed, or
    // the last time it was shown was before the current usage cycle started
    const daysSinceLastShown = lastShownDate ? getDaysSinceDate(lastShownDate) : 0;
    const currentCategories = exceededCategories.join('-');
    const lastShownBeforeCurrentPeriod = moment(subscription?.onDemandPeriodStart)
      .utc()
      .isAfter(moment(lastShownDate).utc());
    if (
      !hasAutoOpenedAlertRef.current &&
      !hasSnoozedAllPrompts() &&
      (daysSinceLastShown >= 1 ||
        currentCategories !== lastShownCategories ||
        lastShownBeforeCurrentPeriod)
    ) {
      hasAutoOpenedAlertRef.current = true;
      overlayState.open();
      setLastShownCategories(currentCategories);
      setLastShownDate(moment().utc().toISOString());
    }
  }, [
    exceededCategories,
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
    organization.id,
    hasSnoozedAllPrompts,
    overlayState,
    subscription?.onDemandPeriodStart,
    lastShownCategories,
    lastShownDate,
    setLastShownCategories,
    setLastShownDate,
  ]);

  const shouldShow = exceededCategories.length > 0 && subscription?.canSelfServe;
  if (!shouldShow || isLoading || isError) {
    return null;
  }

  const onDismiss = ({
    categories,
    eventTypes,
    isManual = false,
  }: {
    categories: DataCategory[];
    eventTypes: EventType[];
    isManual?: boolean;
  }) => {
    // Only snooze prompts for the specific categories passed, not all prompts
    const promptsToSnooze = categories.map(
      category => `${snakeCase(category)}_overage_alert`
    );
    promptsToSnooze.forEach(prompt => {
      if (promptsToCheck.includes(prompt)) {
        snoozePrompt(prompt);
      }
    });
    if (isManual) {
      const analyticsEvent = 'quota_alert.clicked_snooze';
      trackGetsentryAnalytics(analyticsEvent, {
        organization,
        subscription,
        event_types: eventTypes?.sort().join(','),
        is_warning: false,
        source: 'nav-quota-overage',
      });
    }
    overlayState.close();
  };

  return (
    <Fragment>
      <PrimaryNavigation.Button
        analyticsKey="billingStatus"
        label={t('Billing Status')}
        indicator="warning"
        buttonProps={{...overlayTriggerProps, icon: <IconWarning />}}
      />
      {isOpen && (
        <PrimaryNavigation.ButtonOverlay overlayProps={overlayProps}>
          <QuotaExceededContent
            exceededCategories={exceededCategories}
            subscription={subscription}
            organization={organization}
            isDismissed={hasSnoozedAllPrompts()}
            onClick={onDismiss}
          />
        </PrimaryNavigation.ButtonOverlay>
      )}
    </Fragment>
  );
}

const Header = styled('div')`
  background: ${p => p.theme.tokens.background.primary};
  padding: ${p => p.theme.space.xl};
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
`;

const HeaderTitle = styled('h1')`
  font-size: ${p => p.theme.font.size.xl};
  margin-bottom: 0;
`;

const Title = styled('h2')`
  font-size: ${p => p.theme.font.size.lg};
  margin-bottom: 0;
`;

const Body = styled('div')`
  padding: ${p => p.theme.space.xl};
  font-size: ${p => p.theme.font.size.md};
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.md};
`;

const Description = styled('div')`
  text-wrap: pretty;
`;
