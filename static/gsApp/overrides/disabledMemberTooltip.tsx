import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import {displayPlanName} from 'getsentry/utils/billing';

type Props = {children: React.ReactNode};

export function DisabledMemberTooltip({children}: Props) {
  const subscription = useSubscription();

  // only disabling members for plans with exactly 1 member
  const title = subscription
    ? t('Only 1 member allowed with %s Plan', displayPlanName(subscription.planDetails))
    : t('Only 1 member allowed with your current plan');

  return <Tooltip title={title}>{children}</Tooltip>;
}
