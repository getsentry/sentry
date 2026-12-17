import {Tooltip} from '@sentry/scraps/tooltip';

import {t, tct} from 'sentry/locale';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {displayPlanName} from 'getsentry/utils/billing';

type Props = {children: React.ReactNode};

export function DisabledMemberTooltip({children}: Props) {
  const subscription = useSubscription();

  // only disabling members for plans with exactly 1 member
  const title = subscription
    ? tct('Only 1 member allowed with [planName] Plan', {
        planName: displayPlanName(subscription.planDetails),
      })
    : t('Only 1 member allowed with your current plan');

  return (
    <Tooltip aria-label={t('Member limit')} title={title}>
      {children}
    </Tooltip>
  );
}
