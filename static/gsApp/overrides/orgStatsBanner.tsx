import styled from '@emotion/styled';

import {Button} from '@sentry/scraps/button';
import {Flex, Grid} from '@sentry/scraps/layout';

import {Panel} from 'sentry/components/panels/panel';
import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {TextBlock} from 'sentry/views/settings/components/text/textBlock';

import {openUpsellModal} from 'getsentry/actionCreators/modal';
import {AddEventsCTA} from 'getsentry/components/addEventsCTA';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {
  displayBudgetName,
  getBestActionToIncreaseEventLimits,
  hasPerformance,
  isTokenBilledSeer,
} from 'getsentry/utils/billing';
import {isEmergeCategory} from 'getsentry/utils/dataCategory';
import {ButtonWrapper, SubscriptionBody} from 'getsentry/views/subscriptionPage/styles';
import {TrialBadge} from 'getsentry/views/subscriptionPage/trial/badge';

type Props = {organization: Organization; referrer?: string};

export function OrgStatsBanner({organization, referrer}: Props) {
  const subscription = useSubscription({organization});

  if (!subscription) {
    return null;
  }

  if (!subscription.canSelfServe || !hasPerformance(subscription.planDetails)) {
    return null;
  }

  referrer = referrer || 'org-stats';

  const props = {
    organization,
    subscription,
    referrer,
    source: referrer,
    buttonProps: {size: 'sm' as const},
  };
  const exceededCategories = Object.values(subscription.categories).filter(
    category => category.usageExceeded && !isTokenBilledSeer(category)
  );
  // Neither a budget nor a larger plan covers these.
  const isQuotaFixed =
    exceededCategories.length > 0 &&
    exceededCategories.every(({category}) => isEmergeCategory(category));
  const isPaidPlan = subscription.planDetails.totalPrice > 0;
  // only show start trial if on a free plan and trial available
  const showStartTrial = !isPaidPlan && subscription.canTrial;
  const budget = displayBudgetName(subscription.planDetails, {withBudget: true});
  const getTextContent = (): [React.ReactNode, React.ReactNode] => {
    const action = getBestActionToIncreaseEventLimits(organization, subscription);
    if (isQuotaFixed && (action === 'add_events' || action === 'request_add_events')) {
      return ['', ''];
    }
    switch (action) {
      case 'start_trial':
        return [
          t('Try Sentry Business for Free'),
          t("Activate your trial to take advantage of Sentry's Business plan features."),
        ];
      case 'add_events':
        return [
          subscription.onDemandBudgets?.enabled
            ? tct('Increase your [budget]', {budget})
            : tct('Set up your [budget]', {budget}),
          t('Cover usage past your quota, because no one likes dropped data.'),
        ];
      case 'request_add_events':
        return [
          t('Request Additional Quota'),
          t('Bump your Organization’s owner to bump your quota.'),
        ];
      case 'request_upgrade':
        return [
          t('Request an Upgrade to Business'),
          tct(
            '[italicized] your Organization’s owner to upgrade Sentry (See what I did there?).',
            {italicized: <i>{t('Bug')}</i>}
          ),
        ];
      case 'send_to_checkout':
        return [
          t('Upgrade to Business'),
          t(
            'Advanced integrations, deep insights, custom dashboards, and more. Upgrade to Sentry’s Business plan today.'
          ),
        ];
      default:
        return ['', ''];
    }
  };
  const [headerText, subText] = getTextContent();
  if (!headerText && !subText) {
    return null;
  }

  return (
    <Panel>
      <SubscriptionBody>
        <Grid gap="md" autoRows="auto">
          <Flex>
            <Heading>{headerText}</Heading>
            {showStartTrial && (
              <TrialBadge subscription={subscription} organization={organization} />
            )}
          </Flex>
          <SubText>{subText}</SubText>
        </Grid>
        <ButtonWrapper>
          {!isPaidPlan && (
            <Button
              size="sm"
              onClick={() =>
                openUpsellModal({organization, source: `${referrer}.banner`})
              }
            >
              {t('Learn More')}
            </Button>
          )}
          <AddEventsCTA {...props} />
        </ButtonWrapper>
      </SubscriptionBody>
    </Panel>
  );
}

const Heading = styled('span')`
  font-weight: ${p => p.theme.font.weight.sans.regular};
  font-size: ${p => p.theme.font.size.xl};
  margin-right: ${p => p.theme.space.md};
`;

const SubText = styled(TextBlock)`
  color: ${p => p.theme.tokens.content.secondary};
  margin: 0;
`;
