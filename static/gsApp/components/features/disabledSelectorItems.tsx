import {Fragment, useEffect, useEffectEvent, useState} from 'react';
import styled from '@emotion/styled';
import {IconBusiness} from '@sentry/icons/business';
import omit from 'lodash/omit';

import {Flex} from '@sentry/scraps/layout';

import type {SelectorItems} from 'sentry/components/timeRangeSelector/selectorItems';
import type {TimeRangeItem} from 'sentry/components/timeRangeSelector/types';
import {DEFAULT_RELATIVE_PERIODS, MAX_PICKABLE_DAYS} from 'sentry/constants';
import {t} from 'sentry/locale';
import {makeLazyloadComponent} from 'sentry/makeLazyloadComponent';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {isTrial} from 'getsentry/utils/subscriptionChecks';

// The trial and upgrade flow behind the upsell item. It is fetched when the
// item is picked: the items wrap the whole selector, trigger included, so they
// must not wait for it.
const UpsellProvider = makeLazyloadComponent(
  () =>
    import('getsentry/components/upsellProvider').then(module => ({
      default: module.UpsellProvider,
    })),
  null
);

const PREMIUM_PERIODS = ['90d'];

/**
 * Runs the upsell's click handler when it mounts. Key it by the pick it is
 * for, so every pick of the upsell item mounts a new one.
 */
function UpsellRequest({onClick}: {onClick: () => void}) {
  const runOnClick = useEffectEvent(onClick);

  useEffect(() => {
    runOnClick();
  }, []);

  return null;
}

type Props = React.ComponentProps<typeof SelectorItems>;

export function DisabledSelectorItems({
  relativePeriods: relativePeriodsProp,
  shouldShowAbsolute,
  shouldShowRelative,
  handleSelectRelative,
  children,
}: Props) {
  const subscription = useSubscription();
  // Counts how often the upsell item was picked, 0 until the first time
  const [upsellRequest, setUpsellRequest] = useState(0);

  if (!subscription) {
    return null;
  }

  let hasFeature: boolean;

  if (subscription.planDetails) {
    hasFeature = subscription.planDetails.retentionDays === MAX_PICKABLE_DAYS;
  } else {
    hasFeature = true;
  }

  const relativePeriods = relativePeriodsProp ?? DEFAULT_RELATIVE_PERIODS;

  const hasPremiumPeriods = PREMIUM_PERIODS.some(period =>
    Object.hasOwn(relativePeriods, period)
  );
  const shouldOmitPremiumPeriods = !hasFeature && hasPremiumPeriods;
  const omittedRelativePeriods = shouldOmitPremiumPeriods
    ? omit(relativePeriods, PREMIUM_PERIODS)
    : relativePeriods;
  const omittedRelativeArr = Object.entries(omittedRelativePeriods);

  const items = (onSelect: () => void, canTrial: boolean): TimeRangeItem[] => [
    ...(shouldShowRelative
      ? omittedRelativeArr.map(([value, itemLabel]) => ({
          value,
          textValue: typeof itemLabel === 'string' ? itemLabel : String(value),
          label: <SelectorItemLabel>{itemLabel}</SelectorItemLabel>,
        }))
      : []),
    ...(shouldOmitPremiumPeriods
      ? [
          {
            value: '90d-trial',
            textValue:
              typeof relativePeriods['90d'] === 'string'
                ? relativePeriods['90d']
                : '90d-trial',
            label: (
              <SelectorItemLabel>
                <Flex align="center">
                  {relativePeriods['90d']}
                  <StyledIconBusiness data-test-id="power-icon" />
                </Flex>

                <UpsellMessage>
                  {canTrial
                    ? t('Start Trial for Last 90 Days')
                    : t('Upgrade for Last 90 Days')}
                </UpsellMessage>
              </SelectorItemLabel>
            ),
            onSelect,
          },
        ]
      : []),
    ...(shouldShowAbsolute
      ? [
          {
            value: 'absolute',
            textValue: 'absolute',
            label: <SelectorItemLabel>{t('Absolute date')}</SelectorItemLabel>,
          },
        ]
      : []),
  ];

  // Same check as UpsellProvider, which decides what picking the item does
  const canTrial = subscription.canTrial && !isTrial(subscription);

  return (
    <Fragment>
      {children(items(() => setUpsellRequest(request => request + 1), canTrial))}
      {shouldOmitPremiumPeriods && upsellRequest > 0 && (
        <UpsellProvider
          source="90-day"
          onTrialStarted={() => handleSelectRelative('90d')}
          showConfirmation
        >
          {({onClick}) => <UpsellRequest key={upsellRequest} onClick={onClick} />}
        </UpsellProvider>
      )}
    </Fragment>
  );
}

const SelectorItemLabel = styled('div')`
  margin-left: ${p => p.theme.space.xs};
  margin-top: ${p => p.theme.space['2xs']};
  margin-bottom: ${p => p.theme.space['2xs']};
`;

const UpsellMessage = styled('p')`
  font-size: ${p => p.theme.font.size.sm};
  color: ${p => p.theme.tokens.content.secondary};
  margin-bottom: 0;
`;

const StyledIconBusiness = styled(IconBusiness)`
  display: grid;
  align-items: center;
  margin-left: ${p => p.theme.space.xs};
`;
