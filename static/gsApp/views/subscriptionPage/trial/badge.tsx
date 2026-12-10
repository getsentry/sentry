import styled from '@emotion/styled';

import {Tag} from '@sentry/scraps/badge';

import {t, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';

import type {Subscription} from 'getsentry/types';
import {getTrialDaysLeft, getTrialLength, isTrial} from 'getsentry/utils/billing';

type Props = {organization: Organization; subscription: Subscription};

export function TrialBadge({subscription, organization}: Props) {
  if (isTrial(subscription)) {
    return (
      <Tag variant="promotion">
        <TrialText>
          {tn('%s Day Left', '%s Days Left', getTrialDaysLeft(subscription) || 0)}
        </TrialText>
      </Tag>
    );
  }

  if (subscription.canTrial) {
    return (
      <Tag variant="promotion">
        <TrialText>{t('%s Day Trial', getTrialLength(organization))}</TrialText>
      </Tag>
    );
  }
  return null;
}

const TrialText = styled('span')`
  font-weight: ${p => p.theme.font.weight.sans.regular};
`;
